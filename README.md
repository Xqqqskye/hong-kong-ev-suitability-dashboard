# 香港 Robotaxi 车队充电调度

在全港道路网和公共充电设施数据上，模拟无人出租车集中补电。交互页面支持路线查看、主力站停运演练、调度时间轴和基于 GIS 评分的候选站实验。

## 运行

需要 Python 3.11–3.13。运行时直接读取仓库中的压缩数据，不需要 ArcGIS。

```bash
python -m pip install -r requirements.txt
python -m backend.app
```

打开 [交互页面](http://127.0.0.1:8000/)。页面使用简体中文，可切换日常、高峰、极低电量和主力站停运场景。选择车辆后可聚焦路线，拖动时间轴可查看前往、排队、充电和恢复车辆数。

在 24 辆车、随机种子 17 的主力站停运场景中，最近站、逐车最短停运、批量协调的平均停运分别为 39.28、34.98 和 34.85 分钟。批量算法在保留候选站内求得最优排程。结果只描述这一组合成输入。

## 后端与算法

```mermaid
flowchart LR
    A[全港道路与充电设施] --> B[有向图与 Dijkstra]
    C[ArcGIS 约束后评分和停车场] --> D[增设候选站]
    B --> E[到站电量与候选站]
    D --> E
    E --> F[逐车基线和 CP-SAT 批量排程]
    F --> G[预约时段与调度回放]
    G --> H[HTTP API 与地图]
```

- **全港路由。** 使用运输署原项目道路线和行驶方向建立有向图，以 Dijkstra 计算最短路。仅连接共享端点，保留真实道路形状。站点匹配到 150 米内最近地面道路端点，连接距离仅作为质量字段。模型假设车速 30 km/h、能耗 0.2 kWh/km、电池 60 kWh、目标电量 65%、最低到站电量 10%、充电功率 50 kW。
- **批量排程。** 为每辆车枚举到站后满足电量余量的充电站，保留按初始预计完成时间排名前五的站和逐车结果中的站。OR-Tools CP-SAT 为每辆车选一个站，确定开始和完成时间，每个站的同时充电数受其 CCS 枪位数限制。目标为最小化所有已分派车辆的总停运时间。使用 0.01 分钟离散粒度向上取整，限制求解时间。API 区分候选集内最优、限时可行和基线回退。逐车最近与逐车最短停运使用相同车队及初始占用。
- **压力演练。** “主力站停运”将容量排名前五的站从所有策略移除，并在地图标记。候选站取自筛选后得分最高的停车场，在候选站试验中增加两个 CCS 枪位。候选站需与已有 CCS 站相距至少 250 米、离匹配道路端点不超过 100 米，并在约束后栅格上有正分。指标为均值、P95 等候时间和未分派数。时间指标只计成功分派车辆。
- **工程边界。** 车队位置、到站时刻、车速、电量、功率和占用为场景假设。道路覆盖全港源图层的可通行道路，支持不连通分量。没有完整应用转向、时段禁行和停车场入口资料。路由用于运营仿真，上车规划需另有车道级地图和验证。预订只在一次仿真里有效。

## 参考实现与研究

- Google OR-Tools 展示用区间变量表示任务、用资源约束防止任务重叠。本项目用累计容量表示有多个枪位的站点。 [作业车间排程](https://developers.google.com/optimization/scheduling/job_shop) · [OR-Tools GitHub](https://github.com/google/or-tools)
- 电动网约车联合调度研究将到站排队和充电容量纳入车队运营。本项目实现其中的批量充电子问题，采用固定电价和合成补电请求。 [Coordinated vehicle dispatching and charging scheduling](https://orbilu.uni.lu/handle/10993/63841)
- SUMO 的 Stationfinder 在行驶过程中检查电量与可达充电站，并能重选站点。Autoware 则使用 Lanelet2 进行车道级任务规划。两者是场景与接口设计的参考。 [SUMO Stationfinder](https://eclipse.dev/sumo/docs/Simulation/Stationfinder.html) · [Autoware Mission Planner](https://github.com/autowarefoundation/autoware_universe/tree/main/planning/autoware_mission_planner_universe)

## API

| 请求 | 返回 |
| --- | --- |
| `GET /api/v1/network` | 全港路形、充电设施与规划候选站 |
| `POST /api/v1/dispatch` | 各策略的车辆分派、预约时段、路形、指标和求解状态 |
| `GET /api/v1/comparison` | 全局评分和约束后评分的统计对比 |
| `GET /api/v1/layers` | 原有 GIS 栅格统计 |
| `GET /api/v1/health` | 服务健康状态 |

```powershell
$body = @{ scenario = 'outage'; vehicles = 24; seed = 17; include_candidate = $true } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/v1/dispatch -Method Post -ContentType 'application/json' -Body $body
```

```bash
python -m unittest discover -s tests -v
docker build -t hk-fleet-dispatch .
docker run --rm -p 127.0.0.1:8000:8000 hk-fleet-dispatch
```

## 数据与复现

数据包含 36,201 条可通行路段、27,373 个节点、434 处 CCS 充电设施和 2,358 个快充及速充 CCS 接口。道路和充电站源数据的知识产权属于香港特别行政区政府及相关提供方。模拟接入原项目中快充及速充 CCS 计数为正且匹配地面道路成功的设施。 [香港运输署道路网](https://data.gov.hk/en-data/dataset/hk-td-tis_15-road-network-v2) · [香港环保署公共充电器](https://data.gov.hk/en-data/dataset/hk-epd-evcpateam-evc-1) · [DATA.GOV.HK 使用条款](https://data.gov.hk/en/terms-and-conditions) · [CSDI 使用条款](https://portal.csdi.gov.hk/csdi-webpage/doc/TNC)

在含 ArcPy、GDAL 和 SciPy 的 ArcGIS Pro Python 环境中运行导出脚本。

```bash
python scripts/export_hong_kong.py "/path/to/GEOG7302_storymap.gdb" data/hong_kong.json.gz --suitability "/path/to/charger_del"
```

| 全局评分 | 二元约束后评分 |
| :---: | :---: |
| ![全局评分](score.png) | ![约束后评分](del.png) |
| 380,945 个有效像元 | 82,057 个有效像元 |
