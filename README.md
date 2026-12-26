# 节点体检小工具 node-check

测一个 VLESS + WebSocket + Cloudflare 隧道节点还活不活：DNS 解析、TLS 握手、WebSocket 升级（101）三连测，并报延迟。

## 用法

```bash
# 直接给域名和路径
python3 node_check.py xxx.trycloudflare.com /ws-altare

# 或从 Bettbox / Clash 的 YAML 配置里读 server / port / path
python3 node_check.py --config altare-sg-bettbox-secure2.yaml

# 重复测几次，看成功率和平均/最快/最慢延迟
python3 node_check.py --config altare-sg-bettbox-secure2.yaml --repeat 5
```

不需要 UUID，也不会读取或打印任何凭据。纯 Python 标准库，零依赖。

## 怎么看结果

- DNS ❌：隧道域名多半已经变了（服务器重启后临时域名会换），去服务器上看新域名，重新生成配置。
- TLS ✅、WS ❌：隧道通，但节点服务可能没在跑，或 WS 路径写错了。
- 全部 ✅：节点活着。延迟是体检机到隧道的，手机上实际延迟以客户端实测为准。
- 结论带故障分类：`dns_fail` / `tls_fail` / `ws_403` / `ws_404` / `upstream_unreachable` / `*_timeout`，后面跟下一步建议。WS 403 常见于出口代理拦截，先用手机实测确认，别直接判节点坏。

## 来历

和杨一起折腾免费服务器节点时踩的坑：直连超时、临时隧道域名会变、外部探活通了不等于手机能用。这个工具就是把每次手动排查的第一步自动化。

注意：在带出口代理的环境里直连 443 可能被代理拦截，体检结果会误报；请在普通网络下运行。
