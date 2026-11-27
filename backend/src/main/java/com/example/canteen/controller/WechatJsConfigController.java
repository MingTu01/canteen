package com.example.canteen.controller;

import com.example.canteen.dto.ApiResponse;
import com.example.canteen.service.WechatJsSdkService;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

/**
 * 微信公众号 JS-SDK 配置(供 H5 调起扫一扫)。
 * 需员工登录后调用(非白名单路径)。
 */
@RestController
@RequestMapping("/api/wechat")
public class WechatJsConfigController {

    private final WechatJsSdkService jsSdkService;

    public WechatJsConfigController(WechatJsSdkService jsSdkService) {
        this.jsSdkService = jsSdkService;
    }

    @GetMapping("/js-config")
    public ApiResponse<Map<String, Object>> jsConfig(@RequestParam String url) {
        return ApiResponse.success(jsSdkService.getJsConfig(url));
    }
}
