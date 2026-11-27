package com.example.canteen.dto;

import lombok.Data;

/** 核销/校验餐券请求。code 支持扫码得到的签名载荷或手动输入的券码。 */
@Data
public class MealVoucherRedeemDTO {
    private String code;
}
