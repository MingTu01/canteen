package com.example.canteen.controller;

import com.example.canteen.annotation.OperationLog;
import com.example.canteen.dto.ApiResponse;
import com.example.canteen.exception.BusinessException;
import com.example.canteen.exception.SecurityException;
import com.example.canteen.security.SecurityContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.*;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 站点品牌与备案号配置。
 *
 * - 站点名称:后台登录页标题、后台顶栏、浏览器标签页标题的默认值;
 *   门店账号登录后由前端改用该门店名称。
 * - 备案号:开关控制是否展示,展示时链接到工信部备案官网。
 *
 * 存储在 sys_config(全局):site_name / site_icp_enabled / site_icp_number
 * 读取公开(H5 登录页未登录也能显示备案号),写入仅超级管理员。
 */
@RestController
public class SiteConfigController {

    private static final String KEY_NAME = "site_name";
    private static final String KEY_ICP_ENABLED = "site_icp_enabled";
    private static final String KEY_ICP_NUMBER = "site_icp_number";

    private static final String DEF_NAME = "企业智慧食堂";
    private static final String DEF_ICP_NUMBER = "粤ICP备00000000号-1";

    private final JdbcTemplate jdbcTemplate;

    public SiteConfigController(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /** 公开读取:登录页/H5 未登录态展示站点名称与备案号 */
    @GetMapping("/api/system/site")
    public ApiResponse<Map<String, Object>> getSiteConfig() {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("name", readConfig(KEY_NAME, DEF_NAME));
        result.put("icpEnabled", Boolean.parseBoolean(readConfig(KEY_ICP_ENABLED, "false")));
        result.put("icpNumber", readConfig(KEY_ICP_NUMBER, DEF_ICP_NUMBER));
        return ApiResponse.success(result);
    }

    /** 超级管理员保存站点配置 */
    @OperationLog(value = "修改站点品牌与备案", detail = "'站点名称 ' + #body.name")
    @PutMapping("/api/admin/site")
    public ApiResponse<Void> saveSiteConfig(@RequestBody Map<String, Object> body) {
        if (!SecurityContext.isSuperAdmin()) {
            throw new SecurityException("仅超级管理员可修改站点设置");
        }
        if (body.containsKey("name")) {
            String name = str(body.get("name"));
            if (name.isBlank()) throw new BusinessException("站点名称不能为空");
            if (name.length() > 30) throw new BusinessException("站点名称不能超过 30 个字符");
            upsert(KEY_NAME, name);
        }
        if (body.containsKey("icpEnabled")) {
            upsert(KEY_ICP_ENABLED, String.valueOf(Boolean.parseBoolean(str(body.get("icpEnabled")))));
        }
        if (body.containsKey("icpNumber")) {
            String number = str(body.get("icpNumber"));
            if (number.length() > 60) throw new BusinessException("备案号不能超过 60 个字符");
            upsert(KEY_ICP_NUMBER, number);
        }
        return ApiResponse.success(null);
    }

    // ===== 内部方法 =====

    private String readConfig(String key, String def) {
        try {
            List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                    "SELECT config_value FROM sys_config WHERE config_key = ?", key);
            if (rows.isEmpty()) return def;
            Object v = rows.get(0).get("config_value");
            String s = v == null ? "" : String.valueOf(v);
            return s.isBlank() ? def : s;
        } catch (Exception e) {
            return def;
        }
    }

    private void upsert(String key, String value) {
        int updated = jdbcTemplate.update(
                "UPDATE sys_config SET config_value = ? WHERE config_key = ?", value, key);
        if (updated == 0) {
            jdbcTemplate.update(
                    "INSERT INTO sys_config (config_key, config_value, description) VALUES (?, ?, ?)",
                    key, value, "站点品牌与备案配置");
        }
    }

    private String str(Object v) {
        return v == null ? "" : String.valueOf(v).trim();
    }
}
