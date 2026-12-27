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

CREATE TABLE IF NOT EXISTS driver_trip (
  trip_id           VARCHAR(64)     NOT NULL COMMENT '行程单号',
  driver_no         BIGINT          NOT NULL,
  start_addr        VARCHAR(128)    NOT NULL,
  end_addr          VARCHAR(128)    NOT NULL,
  fare              DECIMAL(10,2)   NOT NULL COMMENT '行程收入',
  penalty_amount    DECIMAL(10,2)   NOT NULL DEFAULT 0 COMMENT '违约金/取消费扣罚',
  penalty_reason    VARCHAR(128)    NULL COMMENT '如 司机取消扣违约金',
  status            VARCHAR(32)     NOT NULL COMMENT 'completed|appealing|penalty_reversed|penalty_kept',
  finished_at       DATETIME        NOT NULL,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (trip_id),
  KEY idx_driver_finished (driver_no, finished_at),
  KEY idx_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='司机行程与扣罚';

CREATE TABLE IF NOT EXISTS trip_appeal (
  apply_id          VARCHAR(64)     NOT NULL COMMENT '申诉单号',
  trip_id           VARCHAR(64)     NOT NULL,
  driver_no         BIGINT          NOT NULL,
  userid            VARCHAR(36)     NOT NULL COMMENT '对话用户 UUID',
  reason            VARCHAR(255)    NOT NULL COMMENT '司机申诉理由',
  status            VARCHAR(32)     NOT NULL COMMENT 'submitted|reviewing|approved|rejected|failed',
  result_amount     DECIMAL(10,2)   NULL COMMENT '通过后补回金额',
  result_message    VARCHAR(255)    NULL COMMENT '通过或驳回说明',
  fail_reason       VARCHAR(255)    NULL,
  task_id           VARCHAR(64)     NULL COMMENT '关联 async_task.task_id',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  finished_at       DATETIME        NULL,
  PRIMARY KEY (apply_id),
  UNIQUE KEY uk_trip_open (trip_id),
  KEY idx_driver_created (driver_no, created_at),
  KEY idx_status (status),
  KEY idx_task (task_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='行程判责申诉单';

CREATE TABLE IF NOT EXISTS async_task (
  task_id           VARCHAR(64)     NOT NULL COMMENT '任务句柄',
  task_type         VARCHAR(32)     NOT NULL COMMENT 'trip_appeal',
  biz_id            VARCHAR(64)     NOT NULL COMMENT '业务单号，申诉时=apply_id',
  driver_no         BIGINT          NOT NULL,
  userid            VARCHAR(36)     NOT NULL,
  idempotency_key   VARCHAR(128)    NOT NULL COMMENT '同一意图未终态不重复开任务',
  status            VARCHAR(32)     NOT NULL COMMENT 'accepted|working|completed|failed',
  progress          VARCHAR(32)     NOT NULL COMMENT 'accepted|reviewing|approved|rejected|failed',
  result_json       JSON            NULL COMMENT '终态结果，如 trip_id/approved/result_amount',
  error             VARCHAR(512)    NULL,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  started_at        DATETIME        NULL COMMENT '进入 working 的时间',
  finished_at       DATETIME        NULL COMMENT 'completed/failed 时间',
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (task_id),
  UNIQUE KEY uk_idempotency (idempotency_key),
  KEY idx_biz (task_type, biz_id),
  KEY idx_driver_status (driver_no, status),
  KEY idx_status_updated (status, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='reality 异步任务';

CREATE TABLE IF NOT EXISTS async_task_event (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id         VARCHAR(64)     NOT NULL,
  apply_id        VARCHAR(64)     NOT NULL,
  from_status     VARCHAR(32)     NULL,
  to_status       VARCHAR(32)     NOT NULL COMMENT 'submitted|reviewing|approved|rejected|failed',
  message         VARCHAR(255)    NOT NULL COMMENT '已受理|自动审核中|申诉通过|申诉驳回|失败原因',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_task_created (task_id, created_at),
  KEY idx_apply_created (apply_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='异步任务进度流水';

INSERT INTO driver_trip (
  trip_id, driver_no, start_addr, end_addr, fare,
  penalty_amount, penalty_reason, status, finished_at
) VALUES
  ('TRIP-DEMO-1001', 990290045140, '望京SOHO', '国贸', 38.50,
   20.00, '司机取消扣违约金', 'completed', DATE_SUB(NOW(), INTERVAL 2 HOUR)),
  ('TRIP-DEMO-1002', 990290045140, '中关村', '西二旗', 26.00,
   15.00, '超时取消扣取消费', 'completed', DATE_SUB(NOW(), INTERVAL 1 DAY))
ON DUPLICATE KEY UPDATE
  trip_id = trip_id;

CREATE TABLE IF NOT EXISTS ride_poi (
  poi_id        VARCHAR(64)     NOT NULL,
  name          VARCHAR(128)    NOT NULL,
  alias_text    VARCHAR(255)    NOT NULL DEFAULT '' COMMENT '逗号分隔别名',
  city          VARCHAR(32)     NOT NULL DEFAULT '北京市',
  district      VARCHAR(64)     NOT NULL DEFAULT '',
  lng           DECIMAL(10,6)   NOT NULL,
  lat           DECIMAL(10,6)   NOT NULL,
  seq_no        INT             NOT NULL DEFAULT 0 COMMENT '演示里程序号',
  status        TINYINT         NOT NULL DEFAULT 1,
  PRIMARY KEY (poi_id),
  KEY idx_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='打车演示 POI';

CREATE TABLE IF NOT EXISTS ride_estimate (
  estimate_token VARCHAR(64)    NOT NULL,
  passenger_no   BIGINT         NOT NULL,
  origin_poi_id  VARCHAR(64)    NOT NULL,
  dest_poi_id    VARCHAR(64)    NOT NULL,
  origin_name    VARCHAR(128)   NOT NULL,
  dest_name      VARCHAR(128)   NOT NULL,
  vehicles_json  JSON           NOT NULL,
  expire_at      DATETIME       NOT NULL,
  created_at     DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (estimate_token),
  KEY idx_passenger_created (passenger_no, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='打车预估凭证';

CREATE TABLE IF NOT EXISTS ride_order (
  order_id        VARCHAR(64)    NOT NULL,
  passenger_no    BIGINT         NOT NULL,
  estimate_token  VARCHAR(64)    NOT NULL,
  origin_name     VARCHAR(128)   NOT NULL,
  dest_name       VARCHAR(128)   NOT NULL,
  vehicle_type    VARCHAR(32)    NOT NULL,
  vehicle_name    VARCHAR(64)    NOT NULL,
  price           DECIMAL(10,2)  NOT NULL,
  status          VARCHAR(32)    NOT NULL COMMENT 'matching|accepted|arrived|in_trip|completed|cancelled',
  driver_name     VARCHAR(64)    NULL,
  driver_phone    VARCHAR(32)    NULL,
  car_plate       VARCHAR(32)    NULL,
  cancel_fee      DECIMAL(10,2)  NOT NULL DEFAULT 0,
  created_at      DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  cancelled_at    DATETIME       NULL,
  PRIMARY KEY (order_id),
  KEY idx_passenger_status (passenger_no, status),
  KEY idx_token (estimate_token)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='乘客打车订单';

INSERT INTO ride_poi (poi_id, name, alias_text, city, district, lng, lat, seq_no, status) VALUES
  ('POI-WJ', '望京SOHO', '望京,望京soho', '北京市', '朝阳区', 116.481000, 39.996000, 1, 1),
  ('POI-XZ', '北京西站', '西站,北京西', '北京市', '丰台区', 116.322000, 39.895000, 8, 1),
  ('POI-GM', '国贸', '国贸桥,大望路', '北京市', '朝阳区', 116.461000, 39.909000, 4, 1),
  ('POI-WDK', '五道口', '五道口地铁站', '北京市', '海淀区', 116.338000, 39.992000, 6, 1),
  ('POI-ZGC', '中关村', '中关村大街', '北京市', '海淀区', 116.316000, 39.983000, 7, 1),
  ('POI-XQ', '西二旗', '西二旗地铁站', '北京市', '海淀区', 116.306000, 40.053000, 9, 1),
  ('POI-JC', '首都机场', '首都机场T3,机场', '北京市', '朝阳区', 116.603000, 40.080000, 12, 1),
  ('POI-WD-CY', '万达广场(朝阳店)', '万达,万达广场,朝阳万达', '北京市', '朝阳区', 116.482000, 39.914000, 3, 1),
  ('POI-WD-SJ', '万达广场(石景山店)', '万达,万达广场,石景山万达', '北京市', '石景山区', 116.223000, 39.906000, 10, 1),
  ('POI-WD-TZ', '万达广场(通州店)', '万达,万达广场,通州万达', '北京市', '通州区', 116.657000, 39.909000, 11, 1)
ON DUPLICATE KEY UPDATE
  name = VALUES(name),
  alias_text = VALUES(alias_text),
  district = VALUES(district),
  seq_no = VALUES(seq_no),
  status = VALUES(status);
