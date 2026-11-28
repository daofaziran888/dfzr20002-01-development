# 会展布展协作平台

策展人、设计师和施工团队共同编排展位布局、展品运输与搭建进度，按同一版执行方案完成布展交付。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 场馆规划 | `venue` | 场馆 | 场馆名称、可用面积、层高限制 |
| 场馆测绘 | `venue_survey` | 测绘结果 | 测绘可用面积、版本、签字齐全、签署时间 |
| 换位预留 | `swap_reservation` | 换位预留 | 受理编号、申请人、原展位、换入面积、关联/确认测绘 |
| 展位编排 | `booth` | 展位 | 展位编号、面积尺寸、开口方向 |
| 参展商管理 | `exhibitor` | 参展商 | 企业名称、展品类别、联系人 |
| 方案设计 | `design` | 设计方案 | 设计风格、结构材料、搭建高度 |
| 搭建物料 | `material` | 物料 | 物料名称、规格型号、配额数量 |
| 展品运输 | `transport` | 运输单 | 展品名称、运输方式、预计到达 |
| 搭建进度 | `construction` | 进度节点 | 节点名称、计划日期、完成日期 |
| 用电配置 | `electrical` | 用电回路 | 回路编号、额定功率、所属展位 |
| 安全巡检 | `safety` | 巡检记录 | 检查点位、隐患等级、整改措施 |
| 灯光编排 | `lighting` | 灯光方案 | 灯位坐标、色温设定、光束角度 |
| 影音布置 | `audio_visual` | 影音设备 | 设备型号、安装位置、信号线路 |
| 家具配置 | `furniture` | 家具方案 | 家具类型、摆放位置、数量需求 |
| 导视系统 | `signage` | 导视牌 | 指示内容、安装点位、尺寸规格 |
| 验收清单 | `checklist` | 验收项 | 验收条目、验收标准、负责班组 |
| 变更指令 | `change_order` | 变更单 | 变更内容、影响展位、施工班组 |
| 布展排期 | `schedule` | 排期计划 | 活动名称、布展起始、撤展截止 |
| 交场确认 | `handover` | 交场单 | 交出班组、接收人员、遗留事项 |
| 突发事件 | `incident` | 事件记录 | 事件类型、发生位置、处置班组 |

## 换位预留

场馆规划只登记总可用面积，无法直接回答“还能量出多少可换入面积”。新增的
`可换入展位` 视图（前端 `/swap`，后端 `/api/swap/*`）用**场馆测绘**和**既有展位占用**
给换位预留发面积：

- 可换入余量 = 当次生效测绘可用面积 − 既有展位占用面积（同场馆已确认展位面积合计）。
  场馆登记总余量只作参考，不作为换位口径。
- 当次生效测绘 = 同场馆同展期**签字齐全**的最新版本。签好字送回即为口径，
  “已替代 / 待生效”只是流程状态；未签字草稿和已被覆盖的旧版本不参与裁决。
- 受理后先发预留并返回受理编号，此时不占用余量；**确认换入**时才按确认时的
  生效测绘复核，同一展期已确认预留合计不得超过该次测绘余量。
- `client_request_id` 幂等：断线重投只返回原来那份预留，不新建、不重复占量。
- 放弃只归还该预留自己名下的面积；同申请人其他预留不受影响。
- 未确认或放弃的一方保留原展位（换位单会直接给出保留展位）。
- 测绘口径变小时，超出新余量的已确认预留会被回退为待确认并标记异常。

主要接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/swap/availability` | 可换入展位视图（按场馆/展期） |
| GET | `/api/swap/surveys/compare?venue=&period=` | 测绘版本口径对比 |
| POST | `/api/swap/surveys/{id}/activate` | 补完测绘生效手续 |
| POST | `/api/swap/reservations` | 受理换入申请并发预留 |
| GET | `/api/swap/reservations` | 换位单对照（能否确认/生效测绘/保留展位） |
| GET | `/api/swap/reservations/{id}` | 重新打开一张换位单 |
| POST | `/api/swap/reservations/{id}/confirm` | 按生效测绘复核后确认换入 |
| POST | `/api/swap/reservations/{id}/abandon` | 放弃换位，只归还本预留面积 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载真实业务差异并维持36题位容量。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

领域：应用开发
子方向：web前端/全栈开发
