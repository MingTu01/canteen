-- V33: 客户用餐资格派发(餐券)功能
-- 1. meal_voucher      餐券主表(派发/核销记录)
-- 2. meal_voucher_staff 派发员/核销员权限(独立于员工管理,在餐券模块内维护)
-- 3. sys_config 默认配置(门店可在 store_config 覆盖)

CREATE TABLE IF NOT EXISTS meal_voucher (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    store_id BIGINT NOT NULL COMMENT '门店ID',
    voucher_no VARCHAR(32) NOT NULL COMMENT '券码(唯一,用于手动输入核销)',
    issuer_id BIGINT NOT NULL COMMENT '派发员工ID',
    issuer_name VARCHAR(50) COMMENT '派发员工姓名快照',
    people_count INT NOT NULL DEFAULT 1 COMMENT '券面人数',
    status TINYINT NOT NULL DEFAULT 0 COMMENT '0有效 1已核销 2已作废',
    expire_at DATETIME NOT NULL COMMENT '有效期截止时间',
    redeemed_by_id BIGINT COMMENT '核销员工ID',
    redeemed_by_name VARCHAR(50) COMMENT '核销员工姓名快照',
    redeemed_at DATETIME COMMENT '核销时间',
    voided_by_id BIGINT COMMENT '作废操作员工ID',
    voided_at DATETIME COMMENT '作废时间',
    void_reason VARCHAR(255) COMMENT '作废原因',
    remark VARCHAR(255) COMMENT '备注',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    is_deleted TINYINT NOT NULL DEFAULT 0 COMMENT '逻辑删除',
    CONSTRAINT uk_meal_voucher_no UNIQUE (voucher_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='客户用餐资格餐券';

CREATE INDEX idx_meal_voucher_store ON meal_voucher(store_id);
CREATE INDEX idx_meal_voucher_issuer ON meal_voucher(issuer_id);
CREATE INDEX idx_meal_voucher_status ON meal_voucher(store_id, status);

CREATE TABLE IF NOT EXISTS meal_voucher_staff (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    store_id BIGINT NOT NULL COMMENT '门店ID',
    employee_id BIGINT NOT NULL COMMENT '员工ID',
    permission_type TINYINT NOT NULL COMMENT '1派发 2核销',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uk_mv_staff UNIQUE (store_id, employee_id, permission_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='餐券派发/核销人员权限';

CREATE INDEX idx_mv_staff_store ON meal_voucher_staff(store_id, permission_type);

-- 全局默认配置(门店可在 store_config 覆盖)
INSERT IGNORE INTO sys_config (config_key, config_value, description) VALUES
('voucher_enabled', 'true', '是否启用客户用餐资格派发(餐券)'),
('voucher_max_people', '10', '单张餐券可选人数上限'),
('voucher_default_valid_days', '7', '餐券默认有效天数'),
('voucher_template_image_url', '', '餐券背景图URL'),
('voucher_qr_x', '0.34', '二维码左上角X坐标(占背景图宽度比例)'),
('voucher_qr_y', '0.42', '二维码左上角Y坐标(占背景图高度比例)'),
('voucher_qr_size', '0.32', '二维码边长(占背景图宽度比例)');
