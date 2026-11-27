package com.example.canteen.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestTemplate;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 微信公众号 JS-SDK 配置服务(用于 H5 调起微信「扫一扫」)。
 *
 * 通过 access_token 获取 jsapi_ticket(有效期 7200s,提前 5 分钟刷新),
 * 再对 url + noncestr + timestamp + ticket 做 SHA1 签名。
 *
 * 未配置公众号(WECHAT_APP_ID / WECHAT_APP_SECRET)时返回 enabled=false,
 * 前端自动降级为手动输入券码。
 */
@Service
public class WechatJsSdkService {
    private static final Logger log = LoggerFactory.getLogger(WechatJsSdkService.class);

    private final WechatNotifyService wechatNotifyService;
    private final RestTemplate restTemplate;
    private final SecureRandom random = new SecureRandom();

    @Value("${wechat.app-id:}")
    private String appId;

    /** jsapi_ticket 缓存 */
    private volatile String cachedTicket;
    private volatile long ticketExpireAt = 0L;
    private final Object ticketLock = new Object();

    public WechatJsSdkService(WechatNotifyService wechatNotifyService) {
        this.wechatNotifyService = wechatNotifyService;
        org.springframework.http.client.SimpleClientHttpRequestFactory factory =
                new org.springframework.http.client.SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(5000);
        factory.setReadTimeout(10000);
        this.restTemplate = new RestTemplate(factory);
    }

    /**
     * 生成 wx.config 所需参数。
     * @param url 当前页面完整 URL(不含 #hash,需与前端 location.href.split('#')[0] 一致)
     */
    public Map<String, Object> getJsConfig(String url) {
        Map<String, Object> result = new LinkedHashMap<>();
        if (!wechatNotifyService.isConfigured() || appId == null || appId.isBlank()) {
            result.put("enabled", false);
            result.put("reason", "微信未配置");
            return result;
        }
        String ticket = getJsapiTicket();
        if (ticket == null) {
            result.put("enabled", false);
            result.put("reason", "jsapi_ticket 获取失败");
            return result;
        }
        long timestamp = System.currentTimeMillis() / 1000L;
        String nonceStr = randomHex(16);
        String string1 = "jsapi_ticket=" + ticket
                + "&noncestr=" + nonceStr
                + "&timestamp=" + timestamp
                + "&url=" + url;
        result.put("enabled", true);
        result.put("appId", appId);
        result.put("timestamp", timestamp);
        result.put("nonceStr", nonceStr);
        result.put("signature", sha1Hex(string1));
        return result;
    }

    @SuppressWarnings("unchecked")
    private String getJsapiTicket() {
        long now = System.currentTimeMillis();
        if (cachedTicket != null && now < ticketExpireAt - 5 * 60 * 1000L) {
            return cachedTicket;
        }
        synchronized (ticketLock) {
            now = System.currentTimeMillis();
            if (cachedTicket != null && now < ticketExpireAt - 5 * 60 * 1000L) {
                return cachedTicket;
            }
            String accessToken = wechatNotifyService.getAccessToken();
            if (accessToken == null) {
                return null;
            }
            String url = "https://api.weixin.qq.com/cgi-bin/ticket/getticket"
                    + "?access_token=" + accessToken + "&type=jsapi";
            try {
                ResponseEntity<Map> resp = restTemplate.getForEntity(url, Map.class);
                Map<String, Object> body = resp.getBody();
                if (body == null) return null;
                Object errcode = body.get("errcode");
                if (errcode != null && !"0".equals(errcode.toString())) {
                    log.error("jsapi_ticket 获取失败: errcode={}, errmsg={}", errcode, body.get("errmsg"));
                    return null;
                }
                String ticket = body.get("ticket") == null ? null : body.get("ticket").toString();
                Object expiresIn = body.get("expires_in");
                long expires = expiresIn == null ? 7200L : Long.parseLong(expiresIn.toString());
                if (ticket == null) return null;
                cachedTicket = ticket;
                ticketExpireAt = now + expires * 1000L;
                return ticket;
            } catch (Exception e) {
                log.error("获取 jsapi_ticket 异常: {}", e.getMessage());
                return null;
            }
        }
    }

    private String randomHex(int len) {
        byte[] buf = new byte[len / 2];
        random.nextBytes(buf);
        StringBuilder sb = new StringBuilder(buf.length * 2);
        for (byte b : buf) {
            sb.append(String.format("%02x", b));
        }
        return sb.substring(0, len);
    }

    private String sha1Hex(String input) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-1");
            byte[] digest = md.digest(input.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder(digest.length * 2);
            for (byte b : digest) {
                sb.append(String.format("%02x", b));
            }
            return sb.toString();
        } catch (Exception e) {
            throw new RuntimeException("生成微信签名失败", e);
        }
    }
}
