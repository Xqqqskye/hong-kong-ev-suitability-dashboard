# 香港公共充电设施选址：数据服务与可视化

基于课程 GIS 栅格结果，提供约束前后统计数据的只读 API，并保留 [GitHub Pages 可视化](https://xqqqskye.github.io/hong-kong-ev-suitability-dashboard/)。项目展示数据导入、SQLite 持久化、HTTP 接口、测试、容器化与持续集成。静态页面使用同一份 `stats.json`，当前没有连接在线 API。

## 运行后端

需要 Python 3.11+，无第三方依赖：

```bash
python -m backend.app
```

首次启动从 `stats.json` 幂等导入 SQLite；默认只监听 `127.0.0.1:8000`，数据库可通过 `--db` 指定。

```bash
curl http://127.0.0.1:8000/api/v1/health
curl http://127.0.0.1:8000/api/v1/layers
curl http://127.0.0.1:8000/api/v1/layers/score
curl http://127.0.0.1:8000/api/v1/comparison
python -m unittest discover -s tests -v
```

`GET /api/v1/layers/{name}` 的 name 可为 `score`（全局评分）或 `del`（约束后），不存在返回 404。`comparison` 报告有效像元数差异；该差异本身不能证明每个被排除位置的原因或两个掩膜之间的空间包含关系。

容器运行：`docker build -t ev-dashboard .`，然后 `docker run -p 8000:8000 ev-dashboard`。

## 数据与边界

统计结果来自用户提供的两份 ArcGIS 栅格。`score` 的 0 被原样作为有效值，其含义尚待核查；平均值包含这些 0。实际像元面积约 2887 m²，并非方案描述中的 10 m × 10 m。坐标和空间预览不等于实际场址可行性；电网、产权和需求未核验。

GitHub Pages 只托管静态资源，不运行本仓库的 Python 服务；后端需要另行部署。该服务是课程演示级只读原型，不包含认证、写入、生产级监控或地理坐标逐点查询。
