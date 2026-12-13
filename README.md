# 香港 Robotaxi 車隊充電調度

以九龍道路和公共充電站的 GIS 資料模擬車隊補電。後端按道路可達性、到站電量和充電槍預約時段分派車輛。網頁可選擇營運情境、比較調度策略，並在地圖上查看單車路線。

**Python 標準庫 · SQLite · Dijkstra · Docker · GitHub Actions**

## 啟動 Demo

使用 Python 3.11 或以上版本，在倉庫根目錄執行。已提交精簡的場景資料，運行時無需 ArcGIS。

```bash
python -m backend.app
```

打開 [車隊調度 Demo](http://127.0.0.1:8000/) 。預設尖峰場景包含 12 輛車及隨機種子 17。勾選「加入規劃候選站」可模擬增設兩個接口，點擊車輛編號可查看路線和預約時間。

| 同一批車輛與站點初始狀態 | 平均停運 | P95 等候 | 未分派 |
| --- | ---: | ---: | ---: |
| 路網最近可達站 | 46.45 分鐘 | 28.39 分鐘 | 0 |
| 預估停運最短 | 35.98 分鐘 | 4.58 分鐘 | 0 |
| 預估停運最短，加入規劃候選站 | 35.63 分鐘 | 4.58 分鐘 | 0 |

上述為單個合成場景的可重現結果。平均和 P95 只統計成功分派的車輛，未分派數另列。

## 後端設計

```mermaid
flowchart LR
    G[ArcGIS 路網與站點] --> J[九龍場景 JSON]
    R[約束後評分與停車場] --> J
    J --> D[有向圖與 Dijkstra]
    U[瀏覽器] --> A[HTTP API]
    A --> D
    D --> S[電量檢查與充電槍時段分派]
    S --> A
    A --> L[(SQLite 選址摘要)]
```

- [路網匯出](scripts/export_kowloon.py) 篩選九龍示範範圍，將道路线端點量化到 0.2 m 網格，按源資料的通行方向建圖，保留道路线形。站點匹配至 150 m 內最近地面道路端點。交匯處只透過共享端點連接，未套用完整轉向、時段禁行、停車場入口或實時行車資料。
- [調度引擎](backend/fleet.py) 對每個出發節點用 Dijkstra 搜索，估算到站電量，排除低於 10% 的路線。預估停運時間由行車、等候和充電時間相加。車輛按補電請求時間依序分派，逐槍尋找可容納完整充電時長的可用時段，因此每次模擬內同一槍位的預約不重疊。每個請求獨立重放，預約時段只存在於該次模擬。SQLite 提供原有 GIS 統計查詢。
- 車速 30 km/h、電池 60 kWh、能耗 0.2 kWh/km、充電功率 50 kW、目標電量 65% 均為模型設定。站點初始占用由種子生成，加站前後保留相同既有站點占用。模型定位為車隊營運仿真。
- 規劃場景從範圍內的停車場中選取道路匹配距離不超過 100 m、與現有 CCS 站點直線距離至少 250 m 且有正值評分的最高分停車場。分數來自 `charger_del`，透過 ArcGIS 轉換到源栅格坐標系後取樣。候選停車場 OID 439 得 6.85 分，2 個 CCS 槍位為場景假設，工程可行性及場地權限待核實。

## API

| 方法與路徑 | 用途 |
| --- | --- |
| `GET /api/v1/network` | 道路线形、充電站與規劃候選站 |
| `POST /api/v1/dispatch` | 同一場景的策略對照、分派、路線與停運指標 |
| `GET /api/v1/comparison` | 全局評分 `score` 與約束後 `del` 的統計比較 |
| `GET /api/v1/layers` · `GET /api/v1/layers/{name}` | 選址栅格統計 |
| `GET /api/v1/health` | 服務健康狀態 |

PowerShell 範例

```powershell
$body = @{ scenario = 'peak'; vehicles = 12; seed = 17; include_candidate = $true } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/v1/dispatch -Method Post -ContentType 'application/json' -Body $body
```

```bash
python -m unittest discover -s tests -v
docker build -t hk-fleet-dispatch .
docker run --rm -p 127.0.0.1:8000:8000 hk-fleet-dispatch
```

## 資料

九龍示範資料包含 4,406 條道路、3,120 個節點與 37 個匹配成功的充電站。這 37 個站點的快充與速充 CCS 計數共 221 個接口。資料是原 ArcGIS 專案的快照，實際可用性由營運方確認。道路與充電站來源資料的知識產權屬香港特別行政區政府及相關提供方。 [香港運輸署道路網](https://data.gov.hk/en-data/dataset/hk-td-tis_15-road-network-v2) · [香港環保署公共充電器](https://data.gov.hk/en-data/dataset/hk-epd-evcpateam-evc-1) · [DATA.GOV.HK 使用條款](https://data.gov.hk/en/terms-and-conditions) · [CSDI 使用條款](https://portal.csdi.gov.hk/csdi-webpage/doc/TNC)

在 ArcGIS Pro 的 Python 環境重建場景

```bash
python scripts/export_kowloon.py "/path/to/GEOG7302_storymap.gdb" data/kowloon.json --suitability "/path/to/charger_del"
```

原有 ArcGIS 評分如下。全局評分保留了有效零值，含義待核查。兩張圖的有效像元數可分別查詢，空間差異須逐像元核對。

| 全局評分 | 二元約束後評分 |
| :---: | :---: |
| ![全局評分](score.png) | ![約束後評分](del.png) |
| 380,945 個有效像元 | 82,057 個有效像元 |
