# 香港公共充电设施选址 API

一个基于香港充电设施选址结果的只读数据服务。它把 ArcGIS 导出的全局评分与约束后评分整理成可复用的 JSON API，支持查询两张栅格的统计摘要与对比结果。

**Python 标准库 · SQLite · Docker · GitHub Actions**

## 后端架构

```mermaid
flowchart LR
    A["ArcGIS 栅格\n全局评分 / 约束后评分"] --> B["离线提取\n统计摘要 stats.json"]
    B --> C["启动时校验图层键并导入"]
    C --> D[("SQLite layers")]
    E["API 客户端"] --> F["HTTP 请求处理"]
    F --> G["路由与查询逻辑"]
    G --> D
    F --> H["JSON 响应"]
```

| 层 | 职责 |
| --- | --- |
| 数据输入 | [stats.json](stats.json) 保存从原始栅格提取的有效像元数、分数范围、均值、分位数和像元面积。 |
| 存储 | SQLite 的 `layers.name` 是主键。服务每次启动在事务中按主键执行 UPSERT，重复导入会更新同一图层记录。 |
| 查询 | 通过参数化 SQL 按名称读取记录。服务用有效像元数乘以单像元面积计算面积，再按需计算两图的像元数差值。 |
| HTTP | Python 标准库的 `ThreadingHTTPServer` 接收请求，通过版本化路径返回 JSON 和相应状态码。 |

实现集中在 [backend/app.py](backend/app.py)。离线 GIS 处理与在线请求分开，服务启动和查询均无需 ArcGIS。两个固定图层和低写入量适合用 SQLite 降低启动与部署成本，接口按图层读取摘要即可完成查询。

## API 契约

| 请求 | 返回 |
| --- | --- |
| `GET /api/v1/health` | `200` · 进程存活状态 |
| `GET /api/v1/layers` | `200` · 两个图层的统计摘要 |
| `GET /api/v1/layers/score` | `200` · 全局综合评分摘要 |
| `GET /api/v1/layers/del` | `200` · 二元约束后评分摘要 |
| `GET /api/v1/comparison` | `200` · `before`、`after` 与 `count_difference` |
| `GET /api/v1/layers/unknown` | `404` · `layer_not_found` |

图层对象包含 `name`、`cell_count`、`minimum`、`maximum`、`mean`、`cellarea_m2`、`area_km2` 和 `percentiles`。分位数顺序是 P20、P40、P60、P80。未知路径返回 `404 not_found`。请求期间读取数据库遇到 SQLite 或 I/O 错误时返回 `503 data_unavailable`。

## 启动与验证

在仓库根目录使用 Python 3.11 或以上版本，无需安装第三方包。

```bash
python -m backend.app
```

另开终端查询。在 Windows 上可使用 `curl.exe`。

```bash
curl http://127.0.0.1:8000/api/v1/comparison
python -m unittest discover -s tests -v
```

默认监听本机 `127.0.0.1:8000`，数据库文件可用 `--db` 指定。[自动化测试](tests/test_api.py) 检查统计查询、面积换算、对比、未知图层和重复导入。[CI 工作流](.github/workflows/ci.yml) 在推送和拉取请求时执行测试。

```bash
docker build -t ev-suitability-api .
docker run --rm -p 127.0.0.1:8000:8000 ev-suitability-api
```

## 栅格结果预览

| 全局评分 · `charger_score` | 二元约束后 · `charger_del` |
| :---: | :---: |
| ![香港公共充电设施全局评分栅格](score.png) | ![二元约束后评分栅格](del.png) |
| 380,945 个有效像元 | 82,057 个有效像元 |

两图共用 0–10 色标，深蓝对应低分，暖色对应高分，透明区域对应 NoData。全局评分保留了源栅格中的有效零值，其含义待核查。统计使用交付栅格的实际像元面积，约 2,887 平方米。有效像元数差值只能描述两张图的数量差，逐像元空间差异仍需在 GIS 中核验。

本项目实现的是统计摘要的数据服务。原始像元级空间查询、鉴权与公网部署属于独立的后续工作。
