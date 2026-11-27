package com.example.canteen.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 餐券派发/核销人员权限。
 * 独立于员工管理维护:permissionType=1 派发,2 核销;同一员工可同时拥有两种权限。
 */
@Data
@TableName("meal_voucher_staff")
public class MealVoucherStaff {
    /** 权限类型:派发 */
    public static final int PERM_ISSUE = 1;
    /** 权限类型:核销 */
    public static final int PERM_VERIFY = 2;

    @TableId(type = IdType.AUTO)
    private Long id;
    private Long storeId;
    private Long employeeId;
    /** 1=派发 2=核销 */
    private Integer permissionType;
    private LocalDateTime createdAt;
}
