package com.example.canteen.dto;

import lombok.Data;

/** 餐券门店配置(后台设置页) */
@Data
public class MealVoucherConfigDTO {
    /** 是否启用 */
    private Boolean enabled;
    /** 单券人数上限 */
    private Integer maxPeople;
    /** 默认有效天数 */
    private Integer defaultValidDays;
    /** 背景图 URL */
    private String templateImageUrl;
    /** 二维码左上角 X(占背景图宽度比例 0~1) */
    private Double qrX;
    /** 二维码左上角 Y(占背景图高度比例 0~1) */
    private Double qrY;
    /** 二维码边长(占背景图宽度比例 0~1) */
    private Double qrSize;
    /** 二维码点样式:square/rounded/dots/classy/classy-rounded/extra-rounded */
    private String qrStyle;
    /** 二维码前景色(#RRGGBB) */
    private String qrDarkColor;
    /** 二维码底色(#RRGGBB) */
    private String qrLightColor;
    /** 二维码居中 LOGO 图片 URL */
    private String qrLogoUrl;
    /** 券码文字底色(支持 transparent 或 #RRGGBB) */
    private String codeBgColor;
    /** 券码文字颜色(#RRGGBB) */
    private String codeTextColor;
    /** 人数文字左上角 X(占背景图宽度比例) */
    private Double peopleX;
    /** 人数文字左上角 Y(占背景图高度比例) */
    private Double peopleY;
    /** 人数文字字号(占背景图宽度比例) */
    private Double peopleFont;
    /** 人数文字颜色 */
    private String peopleColor;
    /** 人数文字底色(支持 transparent) */
    private String peopleBgColor;
    /** 券码文字左上角 X */
    private Double codeX;
    /** 券码文字左上角 Y */
    private Double codeY;
    /** 券码文字字号(占背景图宽度比例) */
    private Double codeFont;
}
