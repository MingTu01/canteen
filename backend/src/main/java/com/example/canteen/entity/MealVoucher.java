package com.example.canteen.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 客户用餐资格餐券。
 * 一张券对应 N 人,一次性整张核销;有效期到点失效,未核销可作废。
 */
@Data
@TableName("meal_voucher")
public class MealVoucher {
    @TableId(type = IdType.AUTO)
    private Long id;
    private Long storeId;
    /** 券码(唯一,手动输入核销用) */
    private String voucherNo;
    /** 派发员工ID */
    private Long issuerId;
    /** 派发员工姓名快照 */
    private String issuerName;
    /** 券面人数 */
    private Integer peopleCount;
    /** 0=有效 1=已核销 2=已作废 */
    private Integer status;
    /** 有效期截止时间 */
    private LocalDateTime expireAt;
    private Long redeemedById;
    private String redeemedByName;
    private LocalDateTime redeemedAt;
    private Long voidedById;
    private LocalDateTime voidedAt;
    private String voidReason;
    private String remark;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
    private Integer isDeleted;
}
