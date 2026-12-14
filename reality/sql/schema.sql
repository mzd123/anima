-- Reality 超级版域表（共用 anima 库）
USE anima;

CREATE TABLE IF NOT EXISTS vip_sku (
  sku_id            VARCHAR(64)     NOT NULL COMMENT 'SKU 业务主键',
  spu_no            VARCHAR(64)     NOT NULL COMMENT 'SPU 编号',
  spu_type          VARCHAR(32)     NOT NULL DEFAULT 'super' COMMENT '商品类型',
  name              VARCHAR(128)    NOT NULL COMMENT '展示名',
  card_type         INT             NOT NULL COMMENT '天数/卡类型',
  selling_price     DECIMAL(10,2)   NOT NULL COMMENT '售价',
  crossed_price     DECIMAL(10,2)   NOT NULL COMMENT '划线价',
  min_add_income    DECIMAL(10,2)   NOT NULL DEFAULT 0 COMMENT '承诺最低增收',
  apply_order_token VARCHAR(128)    NOT NULL COMMENT '下单令牌',
  first_buy_flag    TINYINT         NOT NULL DEFAULT 1 COMMENT '是否首购价',
  stock_quantity    INT             NOT NULL DEFAULT 999 COMMENT '库存',
  corner_mark       VARCHAR(64)     NULL COMMENT '角标',
  equities_json     JSON            NULL COMMENT '权益列表 JSON',
  status            TINYINT         NOT NULL DEFAULT 1 COMMENT '1上架 0下架',
  sort_order        INT             NOT NULL DEFAULT 0 COMMENT '排序升序',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (sku_id),
  KEY idx_spu_status_sort (spu_no, status, sort_order)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='超级版可售 SKU';

CREATE TABLE IF NOT EXISTS vip_order (
  order_id          VARCHAR(64)     NOT NULL COMMENT '订单号',
  driver_no         BIGINT          NOT NULL COMMENT '司机编号',
  sku_id            VARCHAR(64)     NOT NULL,
  spu_no            VARCHAR(64)     NOT NULL,
  apply_order_token VARCHAR(128)    NOT NULL,
  name              VARCHAR(128)    NOT NULL,
  card_type         INT             NULL,
  price             DECIMAL(10,2)   NOT NULL,
  status            VARCHAR(32)     NOT NULL COMMENT 'created|paid|cancelled',
  card_no           VARCHAR(64)     NULL COMMENT '支付后发卡号',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  paid_at           DATETIME        NULL,
  PRIMARY KEY (order_id),
  KEY idx_driver_created (driver_no, created_at),
  KEY idx_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='超级版订单';

CREATE TABLE IF NOT EXISTS vip_driver_active (
  driver_no         BIGINT          NOT NULL COMMENT '司机编号',
  card_type         INT             NOT NULL COMMENT '天数',
  card_no           VARCHAR(64)     NOT NULL,
  order_id          VARCHAR(64)     NOT NULL,
  expire_time       DATETIME        NOT NULL,
  min_add_income    DECIMAL(10,2)   NULL,
  max_add_income    DECIMAL(10,2)   NULL,
  total_income      DECIMAL(10,2)   NULL,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (driver_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='司机当前生效超级版';

INSERT INTO vip_sku (
  sku_id, spu_no, spu_type, name, card_type,
  selling_price, crossed_price, min_add_income, apply_order_token,
  first_buy_flag, stock_quantity, corner_mark, equities_json, status, sort_order
) VALUES
  ('REALITY-SKU-3D', 'REALITY-SPU-SUPER', 'super', '3天卡', 3,
   9.90, 19.90, 30.00, 'reality-token-3', 1, 999, '', JSON_ARRAY(), 1, 10),
  ('REALITY-SKU-7D', 'REALITY-SPU-SUPER', 'super', '7天卡', 7,
   19.90, 39.90, 80.00, 'reality-token-7', 1, 999, '', JSON_ARRAY(), 1, 20),
  ('REALITY-SKU-15D', 'REALITY-SPU-SUPER', 'super', '15天卡', 15,
   39.90, 79.90, 200.00, 'reality-token-15', 1, 999, '', JSON_ARRAY(), 1, 30)
ON DUPLICATE KEY UPDATE
  name = VALUES(name),
  selling_price = VALUES(selling_price),
  crossed_price = VALUES(crossed_price),
  min_add_income = VALUES(min_add_income),
  apply_order_token = VALUES(apply_order_token),
  status = VALUES(status),
  sort_order = VALUES(sort_order);
