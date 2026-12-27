# reality

真实世界：业务域 Dubbo 服务。多模块：

```
reality/
  reality-api/     # Dubbo 契约 + DTO（limbs 依赖）
  reality-server/  # Provider，JDBC + Nacos
  sql/schema.sql   # 超级版 + 行程申诉表结构与种子
```

## 职责

- 应用名：`reality`
- 注册中心：Nacos（不用 ZooKeeper）
- 数据：MySQL `anima` + MyBatis（`vip_*`，以及 `driver_trip` / `trip_appeal` / `async_task` / `async_task_event`）
- 当前能力：超级版 `SuperVipService`（预估 / 下单 / 支付）；行程申诉 `AppealService`（发起申诉 / 查任务进度）；乘客打车 `RideHailService`（搜点 / 预估 / 下单 / 查单 / 取消）。审核与行程推进在 reality 内模拟，出参为 DTO

## 运行

```bash
make run-mysql    # 会应用 reality/sql/schema.sql
# 演示前重置申诉数据：make reset-appeal-demo
# Windows：powershell -ExecutionPolicy Bypass -File harness/scripts/reset-trip-appeal-demo.ps1
make run-nacos
cp -n reality/.env.example reality/.env
make run-reality
# HTTP :8082/actuator/health  Dubbo :20880
```
