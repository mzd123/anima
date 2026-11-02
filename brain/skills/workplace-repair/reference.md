# 资产类型

| type | 含义 |
|------|------|
| display | 显示器 |
| keyboard | 键盘 |
| mouse | 鼠标 |
| network | 网口/网线 |
| power | 插座/电源 |
| other | 其他 |

# 夹具数据（联调）

- 默认工位：T3 / 12-08（资产 AST-D01 显示器、AST-K01 键盘、AST-N01 网口）
- network 备件库存为 0：选网口建单会失败（演示「库存卡单」）
- createRepairTicket 的 preferredParts 不决定真实占用；系统固定 partsUsed=1

# 内部 MCP（外层不可见）

getDefaultSeat → listNearbySeats / listSeatAssets → getSeatAsset → checkSpareStock  
→ createRepairTicket → assignEngineer
