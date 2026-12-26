#!/usr/bin/env python3
"""节点体检小工具：测一个 VLESS+WS 隧道节点还活不活、延迟多少。

用法:
  python3 node_check.py <隧道域名> [路径]     # 如 nest-xxx.trycloudflare.com /ws-altare
  python3 node_check.py --config config.yaml  # 从 Bettbox/Clash YAML 里读 server/port/path
不带参数时读同目录 config.yaml（如果有）。
只做体检，不保存任何凭据；UUID 不需要，也不会被读取打印。
"""
import argparse, os, re, socket, ssl, sys, time
from urllib.parse import urlparse

def connect(host, port):
    """直连，或经 https_proxy 环境变量走 HTTP CONNECT 隧道。"""
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    if proxy:
        p = urlparse(proxy)
        sock = socket.create_connection((p.hostname, p.port or 3128), timeout=8)
        req = f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n"
        if p.username:
            import base64
            cred = base64.b64encode(f"{p.username}:{p.password or chr(39)+chr(39)}".encode()).decode()
            req += f"Proxy-Authorization: Basic {cred}\r\n"
        req += "\r\n"
        sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = sock.recv(4096)
            if not chunk: break
            resp += chunk
        if b" 200 " not in resp.splitlines()[0]:
            sock.close(); raise OSError("代理 CONNECT 失败: " + resp.splitlines()[0].decode(errors="replace"))
        return sock
    return socket.create_connection((host, port), timeout=8)

def check_dns(host):
    t0 = time.time()
    try:
        ip = socket.gethostbyname(host)
        return ip, (time.time() - t0) * 1000
    except Exception as e:
        return None, str(e)

def check_tls(host, port=443):
    t0 = time.time()
    try:
        ctx = ssl.create_default_context()
        with connect(host, port) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ss:
                return ss.version(), (time.time() - t0) * 1000
    except Exception as e:
        return None, str(e)

def check_ws(host, path, port=443):
    """发一个 WebSocket upgrade 请求，看是不是 101。"""
    import base64, os
    key = base64.b64encode(os.urandom(16)).decode()
    req = (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
           f"Sec-WebSocket-Version: 13\r\n\r\n")
    t0 = time.time()
    try:
        ctx = ssl.create_default_context()
        with connect(host, port) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ss:
                ss.sendall(req.encode())
                resp = ss.recv(4096).decode(errors="replace")
                status = resp.splitlines()[0] if resp else "(空响应)"
                return status, (time.time() - t0) * 1000
    except Exception as e:
        return None, str(e)

def classify(stage, detail):
    """把失败分成能直接行动的类别，返回 (类别, 建议)。"""
    d = str(detail or "")
    low = d.lower()
    if stage == "dns":
        return "dns_fail", "域名解析不了，隧道多半换了域名或停了，去服务器看新域名"
    if "timed out" in low or "timeout" in low:
        return f"{stage}_timeout", "这一步超时，可能是网络拦截、代理误报或服务没响应，先用手机实测确认"
    if stage == "tls":
        return "tls_fail", "TLS 握手失败，检查域名/SNI、证书和出口代理拦截"
    if "403" in d:
        return "ws_403", "WS 被拒（403），可能是 Cloudflare/出口代理拦截或路径不对，先用手机实测确认，别直接判节点坏"
    if "404" in d:
        return "ws_404", "WS 路径不存在（404），检查 WS 路径写对没有"
    if "502" in d or "503" in d or "504" in d:
        return "upstream_unreachable", "上游不通（502/503/504），隧道连上了但 sing-box 可能没在跑"
    if stage == "ws" and d:
        return "ws_rejected", "WS 没升级成功，检查路径和 sing-box 是否在跑"
    return f"{stage}_fail", "检查这一步的服务和网络"


def parse_config(path):
    text = open(path, encoding="utf-8").read()
    sn = re.search(r"servername:\s*([^\s]+)", text)
    hosts = [h for h in re.findall(r"(?<!name)server:\s*([^\s]+)", text) if h not in ("-",)]
    host = sn.group(1) if sn else (hosts[0] if hosts else None)
    ports = re.findall(r"port:\s*(\d+)", text)
    port = "443" if "443" in ports else (ports[0] if ports else None)
    wspath = re.search(r"path:\s*([^\s]+)", text)
    return (host.strip("'\"") if host else None,
            int(port) if port else 443,
            wspath.group(1).strip("'\"") if wspath else "/")

def main():
    ap = argparse.ArgumentParser(description="节点体检：DNS / TLS / WebSocket 三连测")
    ap.add_argument("host", nargs="?", help="隧道域名，如 xxx.trycloudflare.com")
    ap.add_argument("path", nargs="?", default="/ws-altare", help="WS 路径，默认 /ws-altare")
    ap.add_argument("--config", help="Bettbox/Clash YAML 配置文件路径")
    ap.add_argument("--port", type=int, default=443)
    ap.add_argument("--repeat", type=int, default=1, help="WS 体检重复次数，报成功率和平均/最快/最慢延迟")
    args = ap.parse_args()
    host, port, path = args.host, args.port, args.path
    if args.config:
        host, port, path = parse_config(args.config)
    if not host:
        print("用法: python3 node_check.py <域名> [路径]  或  --config config.yaml")
        return 2
    print(f"体检目标: {host}:{port}{path}")
    ip, dns_ms = check_dns(host)
    print(f"  DNS 解析: {'✅ ' + ip + f' ({dns_ms:.0f}ms)' if ip else '❌ 失败: ' + str(dns_ms)}")
    if not ip:
        kind, advice = classify("dns", dns_ms)
        print(f"结论: [{kind}] {advice}。")
        return 1
    ver, tls_ms = check_tls(host, port)
    print(f"  TLS 握手: {'✅ ' + ver + f' ({tls_ms:.0f}ms)' if ver else '❌ 失败: ' + str(tls_ms)}")
    if not ver:
        kind, advice = classify("tls", tls_ms)
        print(f"结论: [{kind}] {advice}。")
        return 1
    repeat = max(1, args.repeat)
    results = [check_ws(host, path, port) for _ in range(repeat)]
    for i, (status, ws_ms) in enumerate(results, 1):
        ok_i = status and "101" in status
        label = f"WS 升级[{i}/{repeat}]" if repeat > 1 else "WS 升级"
        print(f"  {label}: {'✅ ' if ok_i else '❌ '}{status} ({ws_ms:.0f}ms)" if status else f"  {label}: ❌ {ws_ms}")
    good = [ms for status, ms in results if status and "101" in status]
    ok = bool(good)
    if repeat > 1:
        print(f"  成功率: {len(good)}/{repeat}" + (f"，WS 延迟平均 {sum(good)/len(good):.0f}ms / 最快 {min(good):.0f}ms / 最慢 {max(good):.0f}ms" if good else ""))
    if ok:
        avg = sum(good) / len(good)
        print(f"结论: 节点活着，WS 握手约 {avg:.0f}ms（这是体检机到隧道的延迟，不等于手机实测）。")
        return 0
    last_status, last_ms = results[-1]
    kind, advice = classify("ws", last_status or last_ms)
    print(f"结论: [{kind}] {advice}。")
    return 1

if __name__ == "__main__":
    sys.exit(main())
