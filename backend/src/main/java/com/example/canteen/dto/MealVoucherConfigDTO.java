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
    /** 二维码码眼样式:auto(跟随码点)/square/rounded/dot */
    private String qrEyeStyle;
    /** 二维码容错等级:L/M/Q/H */
    private String qrLevel;
    /** 码点填充方式:none/linear/radial */
    private String qrGradient;
    /** 渐变第二色(第一色为前景色) */
    private String qrGradientColor;
    /** 二维码留白(占二维码尺寸比例 0~0.1) */
    private Double qrMargin;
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
    /** 人数文字字体:default/sans/sansMedium/serif/serifBold(思源系列,免费商用) */
    private String peopleFontFamily;
    /** 人数文字是否加粗 */
    private Boolean peopleBold;
    /** 是否在餐券上显示人数 */
    private Boolean peopleVisible;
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
    /** 券码文字字体:default/sans/sansMedium/serif/serifBold(思源系列,免费商用) */
    private String codeFontFamily;
    /** 券码文字是否加粗 */
    private Boolean codeBold;
    /** 是否在餐券上显示券码 */
    private Boolean codeVisible;
}
