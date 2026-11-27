package com.example.canteen.dto;

import lombok.Data;

import java.time.LocalDateTime;

/** 派发餐券请求(H5 派发员) */
@Data
public class MealVoucherIssueDTO {
    /** 券面人数 */
    private Integer peopleCount;
    /** 有效期截止时间(可空:为空时按门店默认天数计算) */
    private LocalDateTime expireAt;
    /** 备注(可选) */
    private String remark;
}
