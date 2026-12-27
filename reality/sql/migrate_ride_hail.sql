-- 乘客打车演示表。可重复执行。
USE anima;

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
