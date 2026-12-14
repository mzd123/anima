# reality

真实世界：业务域 Dubbo 服务。多模块：

```
reality/
  reality-api/     # Dubbo 契约 + DTO（limbs 依赖）
  reality-server/  # Provider，JDBC + Nacos
  sql/schema.sql   # 超级版表结构与种子 SKU
```

## 职责

- 应用名：`reality`
- 注册中心：Nacos（不用 ZooKeeper）
- 数据：MySQL `anima` + MyBatis（`vip_sku` / `vip_order` / `vip_driver_active`）
- 当前能力：超级版 `SuperVipService`（预估 / 下单 / 支付），出参为 DTO

## 运行

```bash
make run-mysql    # 会应用 reality/sql/schema.sql
make run-nacos
cp -n reality/.env.example reality/.env
make run-reality
# HTTP :8082/actuator/health  Dubbo :20880
```
