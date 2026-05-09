# Telelink Backend Developer Guide

## 1. 文档目的

这份文档面向后续维护 `backend/` 的开发者，目标是回答四个问题：

1. 后端现在的整体结构是什么；
2. 每个目录、每个关键文件分别负责什么；
3. 新增一个后端功能时，应该改哪些目录和文件；
4. 什么地方可以改，什么地方不应该改。

本文档基于当前代码实现整理，默认读者已经具备以下背景：

- 知道本项目后端是一个 **单进程、单 ROS owner 的模块化单体**；
- 知道后端既要处理 HTTP，也要处理 WebSocket，还要统一持有 ROS2 资源；
- 知道后端当前已经完成模块重构，不再依赖旧的根模块薄壳。

---

## 2. 当前后端的总体结构

后端当前采用 **模块化单体** 结构，核心分为 5 层：

- `bootstrap/`：应用装配、依赖注入、生命周期启动/停止。
- `api/`：HTTP 路由、WebSocket handler、协议 schema、统一错误响应。
- `control/`：机器人控制域，负责命令解析、状态存储、ROS 控制写入。
- `observe/`：观测域，负责 topic 发现、schema 推断、实时曲线、录制、查询、导出。
- `shared/`：跨域共用能力，如配置、异常、ROS context、通用类型。

### 2.1 依赖方向

推荐并已落地的依赖方向是：

- `api -> bootstrap/container -> control|observe|shared`
- `bootstrap -> control|observe|shared`
- `control -> shared`
- `observe -> shared`

不要反向依赖。例如：

- `control/` 不应依赖 `api/`
- `observe/` 不应依赖 `api/`
- `shared/` 不应依赖 `control/` 或 `observe/`

### 2.2 运行路径

典型运行路径如下：

1. `telelink_bridge/main.py` 读取配置并启动 FastAPI；
2. `bootstrap/app_factory.py` 创建应用，挂载 routers / ws；
3. `bootstrap/container.py` 构建依赖对象；
4. `bootstrap/lifespan.py` 启动 `RosBridge` 和 `ObserveService`；
5. `api/` 层处理 HTTP/WS 请求；
6. `control/` 和 `observe/` 承载业务逻辑；
7. `shared/` 提供配置、异常、ROS 上下文和通用类型。

---

## 3. backend 根目录结构说明

### 3.1 需要重点关注的目录

- `backend/config/`
- `backend/telelink_bridge/`
- `backend/tests/`

### 3.2 生成物 / 辅助文件

以下内容通常不需要手改：

- `backend/.pytest_cache/`：pytest 缓存
- `backend/telelink_bridge.egg-info/`：打包元数据
- 所有 `__pycache__/`：Python 缓存

---

## 4. 文件级说明

本节按目录列出 **当前应该被维护的文件** 及其作用。

## 4.1 backend 根目录

- `backend/pyproject.toml`
  - Python 包与测试配置。
  - 定义依赖、pytest testpaths、setuptools 打包方式。
  - 当你新增依赖、调整测试发现规则、修改入口脚本时改这里。

- `backend/setup.py`
  - 兼容性打包入口。
  - 一般不需要频繁修改，除非打包方式发生较大变化。

- `backend/DEVELOPER_GUIDE.md`
  - 当前这份开发者指南。

## 4.2 backend/config/

- `backend/config/robot_mapping.yaml`
  - 当前默认运行配置。
  - 定义 server、ROS topic、control policy、observe 参数、机器人映射关系。
  - 这是机器人部署时真正使用的配置文件之一。

- `backend/config/robot_mapping.example.yaml`
  - 配置样例。
  - 用于说明配置格式，避免开发者直接翻实际部署配置。

## 4.3 backend/telelink_bridge/

- `backend/telelink_bridge/__init__.py`
  - 包根入口。
  - 当前非常薄，只用于声明包本身。

- `backend/telelink_bridge/main.py`
  - 进程入口。
  - 负责读取配置、选择 profile、创建 app、调用 uvicorn。
  - 当你调整启动参数或入口行为时改这里。

- `backend/telelink_bridge/static/debug.html`
  - 内置调试页。
  - `GET /` 与 `GET /debug` 都会返回这个文件。

## 4.4 bootstrap/

- `backend/telelink_bridge/bootstrap/__init__.py`
  - 导出 `create_app`、`AppContainer`、`build_container`、`get_container`。
  - 方便外部代码从 `telelink_bridge.bootstrap` 直接导入。

- `backend/telelink_bridge/bootstrap/app_factory.py`
  - FastAPI 应用工厂。
  - 负责：
    - 创建 `FastAPI` 实例；
    - 组装 lifespan；
    - 注册 HTTP routers；
    - 注册 WebSocket routers。
  - 新增 router / ws 时，通常需要在这里注册。

- `backend/telelink_bridge/bootstrap/container.py`
  - 应用依赖容器。
  - 负责：
    - 创建 `config`
    - 创建 `CommandAdapter` / `StateAdapter`
    - 创建 `StateStore`
    - 创建 `RosBridge`
    - 创建 `ObserveService`
    - 创建 `ControlQueryService` / `CommandService`
  - 新增跨模块依赖时，通常从这里接入。

- `backend/telelink_bridge/bootstrap/lifespan.py`
  - 应用生命周期管理。
  - 负责在启动时 `start()`，关闭时 `stop()`：
    - `ros_bridge`
    - `observe_service`
  - 新增需要统一启动/停止的后台组件时，优先改这里。

## 4.5 api/

### 4.5.1 api 根目录

- `backend/telelink_bridge/api/__init__.py`
  - 对外导出统一错误响应辅助函数。

- `backend/telelink_bridge/api/errors.py`
  - 统一 HTTP / WS 错误输出。
  - 负责：
    - `json_error_response()`
    - `error_payload()`
    - `send_ws_error()`
  - API 层的错误格式必须统一从这里出去，不要在 router 里手写多个版本。

### 4.5.2 api/routers/

- `backend/telelink_bridge/api/routers/__init__.py`
  - 聚合导出各 router。

- `backend/telelink_bridge/api/routers/health.py`
  - 提供：
    - `GET /`
    - `GET /debug`
    - `GET /healthz`
    - `GET /readyz`
  - 调试页、健康检查、就绪检查都在这里。

- `backend/telelink_bridge/api/routers/config_meta.py`
  - 提供 `GET /config/meta`。
  - 用于前端拉取控制配置、模板、profile 信息。

- `backend/telelink_bridge/api/routers/control.py`
  - 当前主要提供 `POST /commands/validate`。
  - 负责：
    - 接收 HTTP 请求；
    - 用 schema 校验；
    - 把 DTO 转成 control 领域命令对象；
    - 调用 `CommandService`。

- `backend/telelink_bridge/api/routers/observe.py`
  - 提供所有 `/api/observe/*` HTTP 接口。
  - 包括：
    - status
    - topics
    - schema
    - recordings start/stop/list/detail/fields/query/delete
    - export detail/download
    - mcap download
  - observe 的 HTTP 扩展功能优先改这里。

### 4.5.3 api/ws/

- `backend/telelink_bridge/api/ws/__init__.py`
  - 聚合导出 `robot_ws_router`、`observe_ws_router`。

- `backend/telelink_bridge/api/ws/robot_ws.py`
  - 处理 `WS /ws/robot`。
  - 负责：
    - `subscribe_state`
    - `publish_cmd`
    - `switch_policy`
    - `set_walk_velocity`
    - 状态推送
  - 这里应当只做 WS 协议解析和编排，不直接写 ROS 业务细节。

- `backend/telelink_bridge/api/ws/observe_ws.py`
  - 处理 `WS /ws/observe`。
  - 负责：
    - `observe_watch`
    - `observe_hello`
    - `observe_snapshot`
    - `observe_append`
    - `observe_topics_changed`
    - `observe_recording_state`
    - `observe_warning`
  - observe 实时推送策略主要在这里体现。

### 4.5.4 api/schemas/

- `backend/telelink_bridge/api/schemas/__init__.py`
  - schema 包入口。

- `backend/telelink_bridge/api/schemas/common.py`
  - 通用 DTO：
    - `SchemaBase`
    - 错误结构
    - invalid/error envelope
    - WS error message

- `backend/telelink_bridge/api/schemas/control.py`
  - control HTTP/WS 协议模型。
  - 包括：
    - validate request/response
    - publish request
    - subscribe_state request
    - switch_policy request
    - walk_velocity request
    - ack DTO

- `backend/telelink_bridge/api/schemas/observe.py`
  - observe HTTP/WS 协议模型。
  - 包括：
    - watch request
    - start/query/export request
    - topics/schema/status response
    - snapshot/append/warning/recording_state message
    - recording/export DTO

## 4.6 control/

- `backend/telelink_bridge/control/__init__.py`
  - 导出 control 域公开对象。

- `backend/telelink_bridge/control/models.py`
  - control 域内部模型。
  - 典型对象：
    - `CommandShadow`
    - `Subscription`
    - `PublishCommand`
    - `PolicySwitchCommand`
    - `WalkVelocityCommand`
  - 新增控制命令时，通常先从这里定义领域对象。

- `backend/telelink_bridge/control/state_adapter.py`
  - 把 ROS `SystemState` 风格消息转换成后端统一状态快照。
  - 是 ROS 状态读链路的协议适配层。

- `backend/telelink_bridge/control/command_adapter.py`
  - 把外部 payload / DTO 转成 control 领域命令，并应用到 `CommandShadow`。
  - 负责：
    - 初始 shadow 构建
    - raw template 构建
    - subscription 解析
    - publish command 解析
    - policy switch 解析
    - walk velocity 解析
    - semantic/raw 命令应用
  - 新增控制命令时，通常必改这里。

- `backend/telelink_bridge/control/state_store.py`
  - control 状态与 command shadow 的线程安全存储。
  - 负责：
    - 最新状态快照
    - 状态版本号
    - 条件通知
    - 订阅过滤后的 payload 生成
  - 所有状态推送都应通过它，不要在别处缓存第二份控制状态。

- `backend/telelink_bridge/control/ros_bridge.py`
  - control 域唯一 ROS 写入口。
  - 负责：
    - 订阅系统状态
    - 发布控制命令
    - 切 policy
    - 发 walk velocity
  - 任何控制相关的 ROS 写操作都应集中在这里。

- `backend/telelink_bridge/control/control_query_service.py`
  - control 读服务。
  - 负责：
    - `get_control_state()`
    - `get_config_meta()`
  - 控制域读操作统一从这里出，不要在 router 里自己拼。

- `backend/telelink_bridge/control/command_service.py`
  - control 写服务。
  - 负责：
    - validate
    - publish
    - switch policy
    - set walk velocity
  - 当前它只接收 **已解析的领域命令对象**，不直接吃原始 `dict`。

## 4.7 observe/

- `backend/telelink_bridge/observe/__init__.py`
  - 导出 observe 域公开对象。

- `backend/telelink_bridge/observe/models.py`
  - observe 域模型。
  - 包括：
    - `ObserveField`
    - `ObserveTopic`
    - `ObserveMessageEvent`
    - `ObserveWarning`
    - `RuntimeTopicSnapshot`
    - `ExportRecord`

- `backend/telelink_bridge/observe/runtime.py`
  - observe runtime 抽象及 ROS2 实现。
  - 负责：
    - 发现 topics
    - 创建/销毁订阅
    - 解析 message class
    - 回调 ObserveMessageEvent
  - 如果你要接别的 runtime 或调整 ROS 观测订阅策略，主要改这里。

- `backend/telelink_bridge/observe/schema_introspection.py`
  - schema 推断与数值字段提取逻辑。
  - 负责：
    - 字段目录构建
    - sample-required 处理
    - numeric field 提取
    - 点集下采样

- `backend/telelink_bridge/observe/storage.py`
  - 录制存储基础设施。
  - 负责：
    - recording 相关存储对象
    - SQLite 分析索引写入
    - MCAP sink
    - 导出记录基础模型
  - 与文件系统和持久化最相关。

- `backend/telelink_bridge/observe/topic_catalog_service.py`
  - topic 目录服务门面。
  - 对外暴露 topic 刷新、schema、watch、warning、版本读取。

- `backend/telelink_bridge/observe/live_series_service.py`
  - 实时曲线服务门面。
  - 对外暴露 live series 查询。

- `backend/telelink_bridge/observe/recording_service.py`
  - 录制生命周期服务门面。
  - 对外暴露开始/停止录制、查询 active recording。

- `backend/telelink_bridge/observe/recording_query_service.py`
  - 录制查询/导出门面。
  - 对外暴露：
    - recording list/detail
    - fields
    - query
    - export
    - download path
    - delete
  - 当前 CSV 导出约定：
    - `selectors` 按 `topic` 触发导出（自动扩展该 topic 全部 chartable 字段）
    - 导出文件是 PlotJuggler 宽表（`__time` + `/<topic>/<field_path>`）

- `backend/telelink_bridge/observe/service.py`
  - observe 域主实现。
  - 这是 observe 的编排核心，负责把 runtime / schema / live / recording / query / warning 串起来。
  - 当前虽然已经拆出了多个门面，但真正的行为编排仍主要在这里。
  - 任何 observe 的深层机制改动，大概率都要看这里。

## 4.8 shared/

- `backend/telelink_bridge/shared/__init__.py`
  - shared 域公开导出。

- `backend/telelink_bridge/shared/types.py`
  - 全局配置和通用 dataclass。
  - 包括：
    - `AppConfig`
    - `ServerSettings`
    - `RosSettings`
    - `ControlSettings`
    - `ObserveSettings`
    - 映射与范围类型

- `backend/telelink_bridge/shared/config.py`
  - 配置加载器。
  - 负责：
    - 默认配置路径解析
    - YAML 解析
    - profile 选择与覆盖
    - 唯一性校验
  - 新增配置项、profile 规则、配置校验都在这里改。

- `backend/telelink_bridge/shared/exceptions.py`
  - 全局异常体系。
  - 当前核心异常：
    - `BridgeError`
    - `ValidationError`
    - `ConfigError`

- `backend/telelink_bridge/shared/ros_context.py`
  - `rclpy` 上下文统一获取/释放。
  - 避免多个地方随意初始化/关闭 ROS 上下文。

- `backend/telelink_bridge/shared/logging.py`
  - 共享日志辅助。
  - 当前职责较轻，但应保留为统一日志入口。

## 4.9 tests/

- `backend/tests/__init__.py`
  - 测试包入口。

- `backend/tests/conftest.py`
  - 全局测试夹具。
  - 提供测试用 `AppConfig` 与 fake state message。

- `backend/tests/test_config.py`
  - 配置加载与 profile 覆盖测试。

- `backend/tests/api/__init__.py`
  - API 测试包入口。

- `backend/tests/api/test_websocket.py`
  - 覆盖：
    - debug/health/config_meta
    - validate
    - robot websocket
    - readyz

- `backend/tests/control/__init__.py`
  - control 测试包入口。

- `backend/tests/control/test_adapters.py`
  - 覆盖 `StateAdapter`、`CommandAdapter` 的解析与校验。

- `backend/tests/control/test_state_store.py`
  - 覆盖 `StateStore` 的过滤与状态通知。

- `backend/tests/control/test_ros_bridge.py`
  - 覆盖 `RosBridge` 的控制逻辑。

- `backend/tests/observe/__init__.py`
  - observe 测试包入口。

- `backend/tests/observe/test_observe.py`
  - 覆盖 observe service、HTTP、WebSocket、recording/query/export。

---

## 5. 新增一个后端功能时，该改哪些目录和文件

这一节是最重要的实操指南。

### 5.1 新增一个只读 HTTP 接口

例如：

- 新增 `/api/observe/foo`
- 新增 `/api/control/bar`

通常改这些地方：

1. `api/schemas/*.py`
   - 先定义 request/response DTO。
2. `api/routers/*.py`
   - 新增 route。
3. `control/control_query_service.py` 或 `observe/*service*.py`
   - 写真正的读逻辑。
4. `tests/api/` 或 `tests/observe/`
   - 补接口测试。
5. 如需注册新 router，则改 `bootstrap/app_factory.py`。

原则：

- router 只做协议解析与组装；
- 读逻辑不要直接堆在 router 里；
- 不要在 router 里直接操作 ROS / SQLite / 文件系统。

### 5.2 新增一个控制类 WebSocket 消息

例如给 `/ws/robot` 增加一个新命令类型。

通常改这些地方：

1. `api/schemas/control.py`
   - 定义请求 DTO 和响应 DTO。
2. `control/models.py`
   - 定义领域命令对象。
3. `control/command_adapter.py`
   - 把 DTO / payload 解析成领域命令。
4. `control/command_service.py`
   - 实现该命令的业务编排。
5. `control/ros_bridge.py`
   - 如果涉及 ROS 写入，在这里加能力。
6. `api/ws/robot_ws.py`
   - 注册新的 message type 分支。
7. `tests/control/` + `tests/api/test_websocket.py`
   - 补 adapter/service/ws 回归测试。

判断标准：

- 如果是“协议变化”，先改 `api/schemas/control.py`
- 如果是“命令对象变化”，改 `control/models.py`
- 如果是“命令解析变化”，改 `control/command_adapter.py`
- 如果是“命令执行变化”，改 `control/command_service.py`
- 如果是“ROS 实际发布变化”，改 `control/ros_bridge.py`

### 5.3 新增一个 observe HTTP 功能

例如：

- 新增一种录制查询接口
- 新增一种导出格式
- 新增一个 topic 诊断接口

通常改这些地方：

1. `api/schemas/observe.py`
   - 定义 request/response DTO。
2. `api/routers/observe.py`
   - 新增 endpoint。
3. 选择一个 observe 子模块承载逻辑：
   - topic 相关 → `topic_catalog_service.py`
   - live 曲线相关 → `live_series_service.py`
   - recording 生命周期相关 → `recording_service.py`
   - query/export/download 相关 → `recording_query_service.py`
   - 存储/文件细节相关 → `storage.py`
   - 深层编排逻辑 → `service.py`
4. `tests/observe/test_observe.py`
   - 补 HTTP / service 回归测试。

### 5.4 新增一个 observe WebSocket 功能

例如：

- 新增一个服务端消息类型
- 增强 `observe_watch` 的行为

通常改这些地方：

1. `api/schemas/observe.py`
   - 定义请求/响应 message DTO。
2. `api/ws/observe_ws.py`
   - 接入协议解析、发送时机、消息输出。
3. `observe/service.py`
   - 如果需要新的版本通知、事件驱动或数据编排，在这里改。
4. 需要新领域对象时改 `observe/models.py`
5. `tests/observe/test_observe.py`
   - 补 WebSocket 回归。

### 5.5 新增一个配置项

例如：

- 新增 control 参数
- 新增 observe 限制项
- 新增 profile 覆盖规则

通常改这些地方：

1. `shared/types.py`
   - 给 dataclass 增字段。
2. `shared/config.py`
   - 解析 YAML 并设置默认值。
3. `config/robot_mapping.example.yaml`
   - 更新示例配置。
4. `config/robot_mapping.yaml`
   - 如需要，同步默认运行配置。
5. `tests/test_config.py`
   - 补配置加载/覆盖测试。
6. 如果前端需要感知，改 `control/control_query_service.py` 的 `get_config_meta()`。

### 5.6 新增一种机器人映射或机器人型号

优先通过配置完成，而不是改业务代码。

通常只改：

1. `config/robot_mapping.yaml`
2. `config/robot_mapping.example.yaml`
3. 如需多型号差异，走 `profile`
4. 如有必要补 `tests/test_config.py`

只有在“协议格式、控制能力、observe 机制”真的不同的时候，才去改代码。

### 5.7 新增一个后台组件

例如：

- 新的 runtime worker
- 新的后台同步线程
- 新的启动/关闭资源

通常改这些地方：

1. 具体实现文件（按域落到 `control/` 或 `observe/`）
2. `bootstrap/container.py`
   - 把依赖接入容器。
3. `bootstrap/lifespan.py`
   - 注册启动/停止流程。
4. 相关测试

---

## 6. 开发时的改动原则

### 6.1 应该优先改的地方

- 加 HTTP/WS 协议：先改 `api/schemas/`
- 加控制逻辑：先看 `control/`
- 加观测逻辑：先看 `observe/`
- 加配置：先看 `shared/config.py` + `shared/types.py`
- 加生命周期行为：先看 `bootstrap/`

### 6.2 不应该做的事情

- 不要在 router 里直接写大量业务逻辑；
- 不要在 API 层直接操作 ROS 资源；
- 不要在多个地方分别维护控制状态快照；
- 不要在 observe router / ws 里直接访问 SQLite / 文件系统；
- 不要绕过 schema，手写零散 payload 校验；
- 不要重新引入“根模块大一统文件”。

### 6.3 推荐的增量开发顺序

一个新功能建议按这个顺序落地：

1. 定义 schema / 领域对象
2. 写 service / adapter 逻辑
3. 接入 router / ws
4. 补测试
5. 补文档 / 配置

---

## 7. 常见开发任务速查

### 7.1 我想新增一个 `/api/observe/...` 接口

看这里：

- `backend/telelink_bridge/api/routers/observe.py`
- `backend/telelink_bridge/api/schemas/observe.py`
- `backend/telelink_bridge/observe/recording_query_service.py`
- `backend/telelink_bridge/observe/recording_service.py`
- `backend/telelink_bridge/observe/service.py`
- `backend/tests/observe/test_observe.py`

### 7.2 我想新增一个机器人控制命令

看这里：

- `backend/telelink_bridge/api/schemas/control.py`
- `backend/telelink_bridge/control/models.py`
- `backend/telelink_bridge/control/command_adapter.py`
- `backend/telelink_bridge/control/command_service.py`
- `backend/telelink_bridge/control/ros_bridge.py`
- `backend/telelink_bridge/api/ws/robot_ws.py`
- `backend/tests/control/test_adapters.py`
- `backend/tests/api/test_websocket.py`

### 7.3 我想调整状态推送节奏

看这里：

- control 状态推送：`backend/telelink_bridge/control/state_store.py` + `backend/telelink_bridge/api/ws/robot_ws.py`
- observe 实时推送：`backend/telelink_bridge/observe/service.py` + `backend/telelink_bridge/api/ws/observe_ws.py`

### 7.4 我想调整 ROS topic 或机器人映射

优先看这里：

- `backend/config/robot_mapping.yaml`
- `backend/config/robot_mapping.example.yaml`
- `backend/telelink_bridge/shared/config.py`
- `backend/telelink_bridge/shared/types.py`

### 7.5 我想新增测试

按测试归属放置：

- HTTP / WebSocket 行为 → `backend/tests/api/`
- control 领域逻辑 → `backend/tests/control/`
- observe 领域逻辑 → `backend/tests/observe/`
- 配置 / 启动规则 → `backend/tests/test_config.py` 或新增顶层测试文件

---

## 8. 最后给后续开发者的建议

如果你在新增功能时不知道该放哪，先问自己三个问题：

1. 这是协议问题，还是业务问题，还是基础设施问题？
2. 它属于 control 还是 observe？
3. 它是读操作还是写操作？

通常答案会直接指向正确目录：

- 协议问题 → `api/schemas/`
- API 接入问题 → `api/routers/` 或 `api/ws/`
- control 业务问题 → `control/`
- observe 业务问题 → `observe/`
- 配置 / 异常 / ROS context → `shared/`
- 启动装配问题 → `bootstrap/`

如果还是不确定，优先保持以下原则：

- 协议留在 `api/`
- 业务留在 `control/` 或 `observe/`
- 跨域基础能力留在 `shared/`
- 应用装配留在 `bootstrap/`

这样后续结构就不会再次退化回“所有东西都塞进一个文件”。
