package com.example.canteen.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.IPage;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.example.canteen.dto.MealVoucherConfigDTO;
import com.example.canteen.dto.MealVoucherIssueDTO;
import com.example.canteen.entity.Employee;
import com.example.canteen.entity.MealVoucher;
import com.example.canteen.entity.MealVoucherStaff;
import com.example.canteen.exception.BusinessException;
import com.example.canteen.exception.SecurityException;
import com.example.canteen.mapper.EmployeeMapper;
import com.example.canteen.mapper.MealVoucherMapper;
import com.example.canteen.mapper.MealVoucherStaffMapper;
import com.example.canteen.security.JwtTokenProvider;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.function.Function;
import java.util.stream.Collectors;

/**
 * 客户用餐资格派发(餐券)服务。
 *
 * - 配置:store_config(按门店) → sys_config(全局) → 代码默认值
 * - 权限:meal_voucher_staff 独立维护派发员/核销员
 * - 券:签名载荷 + 一次性整张核销,有效期失效,未核销可作废
 */
@Service
public class MealVoucherService {

    /** 状态:有效 */
    public static final int STATUS_VALID = 0;
    /** 状态:已核销 */
    public static final int STATUS_REDEEMED = 1;
    /** 状态:已作废 */
    public static final int STATUS_VOIDED = 2;

    private static final String KEY_ENABLED = "voucher_enabled";
    private static final String KEY_MAX_PEOPLE = "voucher_max_people";
    private static final String KEY_DEFAULT_DAYS = "voucher_default_valid_days";
    private static final String KEY_TEMPLATE = "voucher_template_image_url";
    private static final String KEY_QR_X = "voucher_qr_x";
    private static final String KEY_QR_Y = "voucher_qr_y";
    private static final String KEY_QR_SIZE = "voucher_qr_size";
    private static final String KEY_QR_STYLE = "voucher_qr_style";
    private static final String KEY_QR_EYE = "voucher_qr_eye_style";
    private static final String KEY_QR_LEVEL = "voucher_qr_level";
    private static final String KEY_QR_GRADIENT = "voucher_qr_gradient";
    private static final String KEY_QR_GRADIENT_COLOR = "voucher_qr_gradient_color";
    private static final String KEY_QR_MARGIN = "voucher_qr_margin";
    private static final String KEY_QR_DARK = "voucher_qr_dark_color";
    private static final String KEY_QR_LIGHT = "voucher_qr_light_color";
    private static final String KEY_QR_LOGO = "voucher_qr_logo_url";
    private static final String KEY_CODE_BG = "voucher_code_bg_color";
    private static final String KEY_CODE_TEXT = "voucher_code_text_color";
    private static final String KEY_PEOPLE_X = "voucher_people_x";
    private static final String KEY_PEOPLE_Y = "voucher_people_y";
    private static final String KEY_PEOPLE_FONT = "voucher_people_font";
    private static final String KEY_PEOPLE_FAMILY = "voucher_people_font_family";
    private static final String KEY_PEOPLE_BOLD = "voucher_people_bold";
    private static final String KEY_PEOPLE_VISIBLE = "voucher_people_visible";
    private static final String KEY_PEOPLE_COLOR = "voucher_people_color";
    private static final String KEY_PEOPLE_BG = "voucher_people_bg_color";
    private static final String KEY_CODE_X = "voucher_code_x";
    private static final String KEY_CODE_Y = "voucher_code_y";
    private static final String KEY_CODE_FONT = "voucher_code_font";
    private static final String KEY_CODE_FAMILY = "voucher_code_font_family";
    private static final String KEY_CODE_BOLD = "voucher_code_bold";
    private static final String KEY_CODE_VISIBLE = "voucher_code_visible";

    private static final String DEF_ENABLED = "true";
    private static final String DEF_MAX_PEOPLE = "10";
    private static final String DEF_DEFAULT_DAYS = "7";
    private static final String DEF_TEMPLATE = "";
    private static final String DEF_QR_X = "0.34";
    private static final String DEF_QR_Y = "0.42";
    private static final String DEF_QR_SIZE = "0.32";
    private static final String DEF_QR_STYLE = "rounded";
    private static final String DEF_QR_EYE = "auto";
    private static final String DEF_QR_LEVEL = "M";
    private static final String DEF_QR_GRADIENT = "none";
    private static final String DEF_QR_GRADIENT_COLOR = "#0065FD";
    private static final String DEF_QR_MARGIN = "0";
    private static final String DEF_QR_DARK = "#1F2329";
    private static final String DEF_QR_LIGHT = "#FFFFFF";
    private static final String DEF_QR_LOGO = "";
    private static final String DEF_CODE_BG = "transparent";
    private static final String DEF_CODE_TEXT = "#1F2329";
    private static final String DEF_PEOPLE_X = "0.34";
    private static final String DEF_PEOPLE_Y = "0.75";
    private static final String DEF_PEOPLE_FONT = "0.055";
    private static final String DEF_PEOPLE_FAMILY = "default";
    private static final String DEF_PEOPLE_BOLD = "true";
    private static final String DEF_PEOPLE_VISIBLE = "true";
    private static final String DEF_PEOPLE_COLOR = "#1F2329";
    private static final String DEF_PEOPLE_BG = "transparent";
    private static final String DEF_CODE_X = "0.34";
    private static final String DEF_CODE_Y = "0.83";
    private static final String DEF_CODE_FONT = "0.038";
    private static final String DEF_CODE_FAMILY = "default";
    private static final String DEF_CODE_BOLD = "false";
    private static final String DEF_CODE_VISIBLE = "true";

    /** 可选的免费商用字体(全部为 OFL 协议) */
    private static final Set<String> FONT_FAMILIES = Set.of("default", "sans", "sansMedium", "serif", "serifBold");
    /** 码眼样式:auto=跟随码点样式 */
    private static final Set<String> QR_EYE_STYLES = Set.of("auto", "square", "rounded", "dot");
    private static final Set<String> QR_LEVELS = Set.of("L", "M", "Q", "H");
    private static final Set<String> QR_GRADIENTS = Set.of("none", "linear", "radial");

    private final MealVoucherMapper voucherMapper;
    private final MealVoucherStaffMapper staffMapper;
    private final EmployeeMapper employeeMapper;
    private final JwtTokenProvider jwtTokenProvider;
    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper = new ObjectMapper();
    private final SecureRandom random = new SecureRandom();

    private static final DateTimeFormatter VOUCHER_NO_FMT = DateTimeFormatter.ofPattern("yyyyMMddHHmmss");
    private static final DateTimeFormatter DATE_TIME_FMT = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    public MealVoucherService(MealVoucherMapper voucherMapper,
                              MealVoucherStaffMapper staffMapper,
                              EmployeeMapper employeeMapper,
                              JwtTokenProvider jwtTokenProvider,
                              JdbcTemplate jdbcTemplate) {
        this.voucherMapper = voucherMapper;
        this.staffMapper = staffMapper;
        this.employeeMapper = employeeMapper;
        this.jwtTokenProvider = jwtTokenProvider;
        this.jdbcTemplate = jdbcTemplate;
    }

    // ==================== 配置 ====================

    public Map<String, Object> getConfig(Long storeId) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("enabled", Boolean.parseBoolean(readConfig(storeId, KEY_ENABLED, DEF_ENABLED)));
        map.put("maxPeople", parseInt(readConfig(storeId, KEY_MAX_PEOPLE, DEF_MAX_PEOPLE), 10));
        map.put("defaultValidDays", parseInt(readConfig(storeId, KEY_DEFAULT_DAYS, DEF_DEFAULT_DAYS), 7));
        map.put("templateImageUrl", readConfig(storeId, KEY_TEMPLATE, DEF_TEMPLATE));
        map.put("qrX", parseDouble(readConfig(storeId, KEY_QR_X, DEF_QR_X), 0.34));
        map.put("qrY", parseDouble(readConfig(storeId, KEY_QR_Y, DEF_QR_Y), 0.42));
        map.put("qrSize", parseDouble(readConfig(storeId, KEY_QR_SIZE, DEF_QR_SIZE), 0.32));
        map.put("qrStyle", readConfig(storeId, KEY_QR_STYLE, DEF_QR_STYLE));
        map.put("qrEyeStyle", readConfig(storeId, KEY_QR_EYE, DEF_QR_EYE));
        map.put("qrLevel", readConfig(storeId, KEY_QR_LEVEL, DEF_QR_LEVEL));
        map.put("qrGradient", readConfig(storeId, KEY_QR_GRADIENT, DEF_QR_GRADIENT));
        map.put("qrGradientColor", readConfig(storeId, KEY_QR_GRADIENT_COLOR, DEF_QR_GRADIENT_COLOR));
        map.put("qrMargin", parseDouble(readConfig(storeId, KEY_QR_MARGIN, DEF_QR_MARGIN), 0));
        map.put("qrDarkColor", readConfig(storeId, KEY_QR_DARK, DEF_QR_DARK));
        map.put("qrLightColor", readConfig(storeId, KEY_QR_LIGHT, DEF_QR_LIGHT));
        map.put("qrLogoUrl", readConfig(storeId, KEY_QR_LOGO, DEF_QR_LOGO));
        map.put("codeBgColor", readConfig(storeId, KEY_CODE_BG, DEF_CODE_BG));
        map.put("codeTextColor", readConfig(storeId, KEY_CODE_TEXT, DEF_CODE_TEXT));
        map.put("peopleX", parseDouble(readConfig(storeId, KEY_PEOPLE_X, DEF_PEOPLE_X), 0.34));
        map.put("peopleY", parseDouble(readConfig(storeId, KEY_PEOPLE_Y, DEF_PEOPLE_Y), 0.75));
        map.put("peopleFont", parseDouble(readConfig(storeId, KEY_PEOPLE_FONT, DEF_PEOPLE_FONT), 0.055));
        map.put("peopleFontFamily", readConfig(storeId, KEY_PEOPLE_FAMILY, DEF_PEOPLE_FAMILY));
        map.put("peopleBold", Boolean.parseBoolean(readConfig(storeId, KEY_PEOPLE_BOLD, DEF_PEOPLE_BOLD)));
        map.put("peopleVisible", Boolean.parseBoolean(readConfig(storeId, KEY_PEOPLE_VISIBLE, DEF_PEOPLE_VISIBLE)));
        map.put("peopleColor", readConfig(storeId, KEY_PEOPLE_COLOR, DEF_PEOPLE_COLOR));
        map.put("peopleBgColor", readConfig(storeId, KEY_PEOPLE_BG, DEF_PEOPLE_BG));
        map.put("codeX", parseDouble(readConfig(storeId, KEY_CODE_X, DEF_CODE_X), 0.34));
        map.put("codeY", parseDouble(readConfig(storeId, KEY_CODE_Y, DEF_CODE_Y), 0.83));
        map.put("codeFont", parseDouble(readConfig(storeId, KEY_CODE_FONT, DEF_CODE_FONT), 0.038));
        map.put("codeFontFamily", readConfig(storeId, KEY_CODE_FAMILY, DEF_CODE_FAMILY));
        map.put("codeBold", Boolean.parseBoolean(readConfig(storeId, KEY_CODE_BOLD, DEF_CODE_BOLD)));
        map.put("codeVisible", Boolean.parseBoolean(readConfig(storeId, KEY_CODE_VISIBLE, DEF_CODE_VISIBLE)));
        return map;
    }

    public void saveConfig(Long storeId, MealVoucherConfigDTO dto) {
        if (storeId == null) throw new BusinessException("缺少门店参数");
        if (dto.getEnabled() != null) {
            upsertStoreConfig(storeId, KEY_ENABLED, dto.getEnabled() ? "true" : "false");
        }
        if (dto.getMaxPeople() != null) {
            int v = dto.getMaxPeople();
            if (v < 1 || v > 999) throw new BusinessException("人数上限需在 1~999 之间");
            upsertStoreConfig(storeId, KEY_MAX_PEOPLE, String.valueOf(v));
        }
        if (dto.getDefaultValidDays() != null) {
            int v = dto.getDefaultValidDays();
            if (v < 1 || v > 3650) throw new BusinessException("默认有效天数需在 1~3650 之间");
            upsertStoreConfig(storeId, KEY_DEFAULT_DAYS, String.valueOf(v));
        }
        if (dto.getTemplateImageUrl() != null) {
            upsertStoreConfig(storeId, KEY_TEMPLATE, normalizeImageUrl(dto.getTemplateImageUrl()));
        }
        if (dto.getQrX() != null) {
            upsertStoreConfig(storeId, KEY_QR_X, String.valueOf(clamp01(dto.getQrX())));
        }
        if (dto.getQrY() != null) {
            upsertStoreConfig(storeId, KEY_QR_Y, String.valueOf(clamp01(dto.getQrY())));
        }
        if (dto.getQrSize() != null) {
            upsertStoreConfig(storeId, KEY_QR_SIZE, String.valueOf(clamp01(dto.getQrSize())));
        }
        if (dto.getQrStyle() != null) {
            String style = dto.getQrStyle().trim();
            if (!Set.of("square", "rounded", "dots", "classy", "classy-rounded", "extra-rounded").contains(style)) {
                throw new BusinessException("不支持的二维码样式");
            }
            upsertStoreConfig(storeId, KEY_QR_STYLE, style);
        }
        if (dto.getQrEyeStyle() != null) {
            String eye = dto.getQrEyeStyle().trim();
            if (!QR_EYE_STYLES.contains(eye)) throw new BusinessException("不支持的二维码码眼样式");
            upsertStoreConfig(storeId, KEY_QR_EYE, eye);
        }
        if (dto.getQrLevel() != null) {
            String level = dto.getQrLevel().trim().toUpperCase();
            if (!QR_LEVELS.contains(level)) throw new BusinessException("不支持的二维码容错等级");
            upsertStoreConfig(storeId, KEY_QR_LEVEL, level);
        }
        if (dto.getQrGradient() != null) {
            String gradient = dto.getQrGradient().trim();
            if (!QR_GRADIENTS.contains(gradient)) throw new BusinessException("不支持的二维码渐变方式");
            upsertStoreConfig(storeId, KEY_QR_GRADIENT, gradient);
        }
        if (dto.getQrGradientColor() != null) {
            upsertStoreConfig(storeId, KEY_QR_GRADIENT_COLOR,
                    normalizeColor(dto.getQrGradientColor(), DEF_QR_GRADIENT_COLOR));
        }
        if (dto.getQrMargin() != null) {
            upsertStoreConfig(storeId, KEY_QR_MARGIN, String.valueOf(clamp(dto.getQrMargin(), 0, 0.1)));
        }
        if (dto.getQrDarkColor() != null) {
            upsertStoreConfig(storeId, KEY_QR_DARK, normalizeColor(dto.getQrDarkColor(), "#1F2329"));
        }
        if (dto.getQrLightColor() != null) {
            upsertStoreConfig(storeId, KEY_QR_LIGHT, normalizeColor(dto.getQrLightColor(), "#FFFFFF"));
        }
        if (dto.getQrLogoUrl() != null) {
            upsertStoreConfig(storeId, KEY_QR_LOGO, normalizeImageUrl(dto.getQrLogoUrl()));
        }
        if (dto.getCodeBgColor() != null) {
            upsertStoreConfig(storeId, KEY_CODE_BG, normalizeColor(dto.getCodeBgColor(), DEF_CODE_BG));
        }
        if (dto.getCodeTextColor() != null) {
            upsertStoreConfig(storeId, KEY_CODE_TEXT, normalizeColor(dto.getCodeTextColor(), DEF_CODE_TEXT));
        }
        if (dto.getPeopleX() != null) {
            upsertStoreConfig(storeId, KEY_PEOPLE_X, String.valueOf(clamp01(dto.getPeopleX())));
        }
        if (dto.getPeopleY() != null) {
            upsertStoreConfig(storeId, KEY_PEOPLE_Y, String.valueOf(clamp01(dto.getPeopleY())));
        }
        if (dto.getPeopleFont() != null) {
            upsertStoreConfig(storeId, KEY_PEOPLE_FONT, String.valueOf(clamp01(dto.getPeopleFont())));
        }
        if (dto.getPeopleFontFamily() != null) {
            String family = dto.getPeopleFontFamily().trim();
            if (!FONT_FAMILIES.contains(family)) throw new BusinessException("不支持的人数文字字体");
            upsertStoreConfig(storeId, KEY_PEOPLE_FAMILY, family);
        }
        if (dto.getPeopleBold() != null) {
            upsertStoreConfig(storeId, KEY_PEOPLE_BOLD, dto.getPeopleBold() ? "true" : "false");
        }
        if (dto.getPeopleVisible() != null) {
            upsertStoreConfig(storeId, KEY_PEOPLE_VISIBLE, dto.getPeopleVisible() ? "true" : "false");
        }
        if (dto.getPeopleColor() != null) {
            upsertStoreConfig(storeId, KEY_PEOPLE_COLOR, normalizeColor(dto.getPeopleColor(), DEF_PEOPLE_COLOR));
        }
        if (dto.getPeopleBgColor() != null) {
            upsertStoreConfig(storeId, KEY_PEOPLE_BG, normalizeColor(dto.getPeopleBgColor(), DEF_PEOPLE_BG));
        }
        if (dto.getCodeX() != null) {
            upsertStoreConfig(storeId, KEY_CODE_X, String.valueOf(clamp01(dto.getCodeX())));
        }
        if (dto.getCodeY() != null) {
            upsertStoreConfig(storeId, KEY_CODE_Y, String.valueOf(clamp01(dto.getCodeY())));
        }
        if (dto.getCodeFont() != null) {
            upsertStoreConfig(storeId, KEY_CODE_FONT, String.valueOf(clamp01(dto.getCodeFont())));
        }
        if (dto.getCodeFontFamily() != null) {
            String family = dto.getCodeFontFamily().trim();
            if (!FONT_FAMILIES.contains(family)) throw new BusinessException("不支持的券码文字字体");
            upsertStoreConfig(storeId, KEY_CODE_FAMILY, family);
        }
        if (dto.getCodeBold() != null) {
            upsertStoreConfig(storeId, KEY_CODE_BOLD, dto.getCodeBold() ? "true" : "false");
        }
        if (dto.getCodeVisible() != null) {
            upsertStoreConfig(storeId, KEY_CODE_VISIBLE, dto.getCodeVisible() ? "true" : "false");
        }
    }

    private String normalizeColor(String raw, String fallback) {
        String v = raw == null ? "" : raw.trim();
        if ("transparent".equalsIgnoreCase(v)) return "transparent";
        if (v.matches("^#[0-9a-fA-F]{6}$")) return v.toUpperCase();
        if (v.matches("^#[0-9a-fA-F]{3}$")) return v.toUpperCase();
        return fallback;
    }

    /**
     * 只存 /uploads/ 原始路径。
     * 前端拿到的 URL 会被响应序列化器附加 sig/exp(以及上传时的 v 版本号),
     * 若原样存回,sig 过期后图片将无法再次签名。
     */
    private String normalizeImageUrl(String raw) {
        if (raw == null) return null;
        String v = raw.trim();
        if (!v.startsWith("/uploads/")) return v;
        int q = v.indexOf('?');
        return q >= 0 ? v.substring(0, q) : v;
    }

    // ==================== 派发员/核销员权限 ====================

    public List<Map<String, Object>> listStaff(Long storeId) {
        if (storeId == null) return Collections.emptyList();
        List<MealVoucherStaff> rows = staffMapper.selectList(new LambdaQueryWrapper<MealVoucherStaff>()
                .eq(MealVoucherStaff::getStoreId, storeId)
                .orderByAsc(MealVoucherStaff::getPermissionType)
                .orderByAsc(MealVoucherStaff::getId));
        if (rows.isEmpty()) return Collections.emptyList();

        Set<Long> ids = rows.stream().map(MealVoucherStaff::getEmployeeId)
                .filter(Objects::nonNull).collect(Collectors.toSet());
        Map<Long, Employee> empMap = ids.isEmpty() ? Collections.emptyMap()
                : employeeMapper.selectBatchIds(ids).stream()
                    .collect(Collectors.toMap(Employee::getId, Function.identity()));

        List<Map<String, Object>> result = new ArrayList<>(rows.size());
        for (MealVoucherStaff s : rows) {
            Employee e = empMap.get(s.getEmployeeId());
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("id", s.getId());
            m.put("employeeId", s.getEmployeeId());
            m.put("permissionType", s.getPermissionType());
            m.put("name", e == null ? "" : e.getName());
            m.put("cardNo", e == null ? "" : e.getCardNo());
            m.put("phone", e == null ? "" : e.getPhone());
            m.put("createdAt", s.getCreatedAt());
            result.add(m);
        }
        return result;
    }

    public void addStaff(Long storeId, Long employeeId, Integer permissionType) {
        if (storeId == null || employeeId == null) throw new BusinessException("缺少参数");
        int type = permissionType == null ? 0 : permissionType;
        if (type != MealVoucherStaff.PERM_ISSUE && type != MealVoucherStaff.PERM_VERIFY) {
            throw new BusinessException("权限类型不合法");
        }
        Employee emp = employeeMapper.selectById(employeeId);
        if (emp == null || !storeId.equals(emp.getStoreId())) {
            throw new BusinessException("员工不存在或不属于当前门店");
        }
        Long exist = staffMapper.selectCount(new LambdaQueryWrapper<MealVoucherStaff>()
                .eq(MealVoucherStaff::getStoreId, storeId)
                .eq(MealVoucherStaff::getEmployeeId, employeeId)
                .eq(MealVoucherStaff::getPermissionType, type));
        if (exist != null && exist > 0) return;
        MealVoucherStaff s = new MealVoucherStaff();
        s.setStoreId(storeId);
        s.setEmployeeId(employeeId);
        s.setPermissionType(type);
        s.setCreatedAt(LocalDateTime.now());
        staffMapper.insert(s);
    }

    public void removeStaff(Long storeId, Long employeeId, Integer permissionType) {
        if (storeId == null || employeeId == null) throw new BusinessException("缺少参数");
        staffMapper.delete(new LambdaQueryWrapper<MealVoucherStaff>()
                .eq(MealVoucherStaff::getStoreId, storeId)
                .eq(MealVoucherStaff::getEmployeeId, employeeId)
                .eq(MealVoucherStaff::getPermissionType, permissionType));
    }

    public boolean hasPermission(Long storeId, Long employeeId, int permissionType) {
        if (storeId == null || employeeId == null) return false;
        Long c = staffMapper.selectCount(new LambdaQueryWrapper<MealVoucherStaff>()
                .eq(MealVoucherStaff::getStoreId, storeId)
                .eq(MealVoucherStaff::getEmployeeId, employeeId)
                .eq(MealVoucherStaff::getPermissionType, permissionType));
        return c != null && c > 0;
    }

    /** 搜索门店员工(用于后台添加派发员/核销员) */
    public List<Map<String, Object>> searchEmployees(Long storeId, String keyword) {
        if (storeId == null) return Collections.emptyList();
        LambdaQueryWrapper<Employee> w = new LambdaQueryWrapper<Employee>()
                .eq(Employee::getStoreId, storeId)
                .eq(Employee::getIsDeleted, 0);
        if (keyword != null && !keyword.isBlank()) {
            String kw = keyword.trim();
            w.and(q -> q.like(Employee::getName, kw)
                    .or().like(Employee::getCardNo, kw)
                    .or().like(Employee::getPhone, kw));
        }
        w.orderByAsc(Employee::getId).last("LIMIT 30");
        List<Employee> list = employeeMapper.selectList(w);
        List<Map<String, Object>> result = new ArrayList<>(list.size());
        for (Employee e : list) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("employeeId", e.getId());
            m.put("name", e.getName());
            m.put("cardNo", e.getCardNo());
            m.put("phone", e.getPhone());
            result.add(m);
        }
        return result;
    }

    // ==================== 派发 ====================

    @Transactional
    public Map<String, Object> issue(Long storeId, Long employeeId, MealVoucherIssueDTO dto) {
        Map<String, Object> cfg = getConfig(storeId);
        if (!Boolean.TRUE.equals(cfg.get("enabled"))) {
            throw new BusinessException("餐券派发未启用");
        }
        if (!hasPermission(storeId, employeeId, MealVoucherStaff.PERM_ISSUE)) {
            throw new SecurityException("无餐券派发权限");
        }
        Employee issuer = employeeMapper.selectById(employeeId);
        if (issuer == null || !storeId.equals(issuer.getStoreId())) {
            throw new SecurityException("派发员工身份异常");
        }
        int maxPeople = (Integer) cfg.get("maxPeople");
        int people = dto.getPeopleCount() == null ? 1 : dto.getPeopleCount();
        if (people < 1 || people > maxPeople) {
            throw new BusinessException("人数需在 1~" + maxPeople + " 之间");
        }
        int defaultDays = (Integer) cfg.get("defaultValidDays");
        LocalDateTime expireAt = dto.getExpireAt() != null
                ? dto.getExpireAt()
                : LocalDate.now().plusDays(defaultDays).atTime(23, 59, 59);
        if (!expireAt.isAfter(LocalDateTime.now())) {
            throw new BusinessException("有效期必须晚于当前时间");
        }

        String voucherNo = generateVoucherNo();
        MealVoucher v = new MealVoucher();
        v.setStoreId(storeId);
        v.setVoucherNo(voucherNo);
        v.setIssuerId(employeeId);
        v.setIssuerName(issuer.getName());
        v.setPeopleCount(people);
        v.setStatus(STATUS_VALID);
        v.setExpireAt(expireAt);
        v.setRemark(dto.getRemark());
        v.setCreatedAt(LocalDateTime.now());
        v.setUpdatedAt(LocalDateTime.now());
        v.setIsDeleted(0);
        voucherMapper.insert(v);

        return buildIssueResult(v, cfg);
    }

    /** 重发:派发员重新生成自己券的二维码载荷(用于「我的派发」再次合成图片) */
    public Map<String, Object> regeneratePayload(Long storeId, Long employeeId, Long voucherId) {
        MealVoucher v = voucherMapper.selectById(voucherId);
        if (v == null || !storeId.equals(v.getStoreId())) {
            throw new BusinessException("餐券不存在");
        }
        if (employeeId == null || !employeeId.equals(v.getIssuerId())) {
            throw new SecurityException("只能重发自己派发的餐券");
        }
        if (v.getStatus() != null && v.getStatus() == STATUS_REDEEMED) {
            throw new BusinessException("该餐券已核销");
        }
        if (v.getStatus() != null && v.getStatus() == STATUS_VOIDED) {
            throw new BusinessException("该餐券已作废");
        }
        if (v.getExpireAt() != null && v.getExpireAt().isBefore(LocalDateTime.now())) {
            throw new BusinessException("该餐券已过期");
        }
        return buildIssueResult(v, getConfig(storeId));
    }

    /** 组装派发/重发返回结构(签名载荷 + 合成配置) */
    private Map<String, Object> buildIssueResult(MealVoucher v, Map<String, Object> cfg) {
        long expireEpoch = v.getExpireAt().atZone(ZoneId.systemDefault()).toInstant().toEpochMilli();
        String sign = jwtTokenProvider.generateVoucherSign(v.getVoucherNo(), v.getStoreId(), v.getId(), expireEpoch);
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("v", 1);
        payload.put("no", v.getVoucherNo());
        payload.put("sid", v.getStoreId());
        payload.put("vid", v.getId());
        payload.put("exp", expireEpoch);
        payload.put("sign", sign);

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("id", v.getId());
        result.put("voucherNo", v.getVoucherNo());
        result.put("peopleCount", v.getPeopleCount());
        result.put("expireAt", v.getExpireAt());
        result.put("payload", toJson(payload));
        result.put("templateImageUrl", cfg.get("templateImageUrl"));
        result.put("qrX", cfg.get("qrX"));
        result.put("qrY", cfg.get("qrY"));
        result.put("qrSize", cfg.get("qrSize"));
        result.put("qrStyle", cfg.get("qrStyle"));
        result.put("qrEyeStyle", cfg.get("qrEyeStyle"));
        result.put("qrLevel", cfg.get("qrLevel"));
        result.put("qrGradient", cfg.get("qrGradient"));
        result.put("qrGradientColor", cfg.get("qrGradientColor"));
        result.put("qrMargin", cfg.get("qrMargin"));
        result.put("qrDarkColor", cfg.get("qrDarkColor"));
        result.put("qrLightColor", cfg.get("qrLightColor"));
        result.put("qrLogoUrl", cfg.get("qrLogoUrl"));
        result.put("codeBgColor", cfg.get("codeBgColor"));
        result.put("codeTextColor", cfg.get("codeTextColor"));
        result.put("peopleX", cfg.get("peopleX"));
        result.put("peopleY", cfg.get("peopleY"));
        result.put("peopleFont", cfg.get("peopleFont"));
        result.put("peopleFontFamily", cfg.get("peopleFontFamily"));
        result.put("peopleBold", cfg.get("peopleBold"));
        result.put("peopleVisible", cfg.get("peopleVisible"));
        result.put("peopleColor", cfg.get("peopleColor"));
        result.put("peopleBgColor", cfg.get("peopleBgColor"));
        result.put("codeX", cfg.get("codeX"));
        result.put("codeY", cfg.get("codeY"));
        result.put("codeFont", cfg.get("codeFont"));
        result.put("codeFontFamily", cfg.get("codeFontFamily"));
        result.put("codeBold", cfg.get("codeBold"));
        result.put("codeVisible", cfg.get("codeVisible"));
        return result;
    }

    /** 我的派发记录(date 不为空时只返回该自然日派发的记录) */
    public IPage<MealVoucher> myIssued(Long storeId, Long employeeId, Integer status, LocalDate date, int page, int size) {
        LambdaQueryWrapper<MealVoucher> w = new LambdaQueryWrapper<MealVoucher>()
                .eq(MealVoucher::getStoreId, storeId)
                .eq(MealVoucher::getIssuerId, employeeId)
                .orderByDesc(MealVoucher::getId);
        if (status != null) w.eq(MealVoucher::getStatus, status);
        if (date != null) {
            w.ge(MealVoucher::getCreatedAt, date.atStartOfDay())
                    .lt(MealVoucher::getCreatedAt, date.plusDays(1).atStartOfDay());
        }
        return voucherMapper.selectPage(new Page<>(page, size), w);
    }

    // ==================== 校验 / 核销 ====================

    /**
     * H5 核销记录:按天汇总(默认今天)。
     * 返回按派发员聚合的人数/张数,以及当天明细,0 点自然切换新的一天。
     */
    public Map<String, Object> dailyRedeemRecords(Long storeId, LocalDate date) {
        LocalDate day = date == null ? LocalDate.now() : date;
        LocalDateTime start = day.atStartOfDay();
        LocalDateTime end = start.plusDays(1);
        List<MealVoucher> list = voucherMapper.selectList(new LambdaQueryWrapper<MealVoucher>()
                .eq(MealVoucher::getStoreId, storeId)
                .eq(MealVoucher::getStatus, STATUS_REDEEMED)
                .ge(MealVoucher::getRedeemedAt, start)
                .lt(MealVoucher::getRedeemedAt, end)
                .orderByAsc(MealVoucher::getRedeemedAt));
        Map<String, Map<String, Object>> groups = new LinkedHashMap<>();
        List<Map<String, Object>> records = new ArrayList<>();
        int totalPeople = 0;
        for (MealVoucher v : list) {
            int people = v.getPeopleCount() == null ? 0 : v.getPeopleCount();
            totalPeople += people;
            String issuer = v.getIssuerName() == null || v.getIssuerName().isBlank()
                    ? "未知派发员" : v.getIssuerName();
            Map<String, Object> g = groups.computeIfAbsent(issuer, k -> {
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("issuerName", k);
                m.put("people", 0);
                m.put("count", 0);
                return m;
            });
            g.put("people", (Integer) g.get("people") + people);
            g.put("count", (Integer) g.get("count") + 1);
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("voucherNo", v.getVoucherNo());
            r.put("issuerName", issuer);
            r.put("peopleCount", people);
            r.put("redeemedByName", v.getRedeemedByName());
            r.put("redeemedAt", v.getRedeemedAt());
            records.add(r);
        }
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("date", day.toString());
        result.put("totalPeople", totalPeople);
        result.put("totalCount", list.size());
        result.put("groups", new ArrayList<>(groups.values()));
        result.put("records", records);
        return result;
    }

    /** 扫码/手输 → 预览券信息(不改变状态) */
    public Map<String, Object> verify(Long storeId, String code) {
        MealVoucher v = resolveVoucher(storeId, code);
        Map<String, Object> m = toPreview(v);
        m.put("canRedeem", Boolean.TRUE.equals(m.get("canRedeem")));
        return m;
    }

    /** 确认核销:一次性整张核销,原子更新防并发 */
    @Transactional
    public Map<String, Object> redeem(Long storeId, Long verifierId, String code) {
        if (!hasPermission(storeId, verifierId, MealVoucherStaff.PERM_VERIFY)) {
            throw new SecurityException("无餐券核销权限");
        }
        Employee verifier = employeeMapper.selectById(verifierId);
        if (verifier == null || !storeId.equals(verifier.getStoreId())) {
            throw new SecurityException("核销员工身份异常");
        }
        MealVoucher v = resolveVoucher(storeId, code);
        if (v.getStatus() != null && v.getStatus() == STATUS_REDEEMED) {
            throw new BusinessException("该餐券已核销");
        }
        if (v.getStatus() != null && v.getStatus() == STATUS_VOIDED) {
            throw new BusinessException("该餐券已作废");
        }
        if (v.getExpireAt() != null && v.getExpireAt().isBefore(LocalDateTime.now())) {
            throw new BusinessException("该餐券已过期");
        }
        LocalDateTime now = LocalDateTime.now();
        UpdateWrapper<MealVoucher> uw = new UpdateWrapper<MealVoucher>()
                .eq("id", v.getId())
                .eq("store_id", storeId)
                .eq("status", STATUS_VALID)
                .eq("is_deleted", 0)
                .gt("expire_at", now)
                .set("status", STATUS_REDEEMED)
                .set("redeemed_by_id", verifierId)
                .set("redeemed_by_name", verifier.getName())
                .set("redeemed_at", now)
                .set("updated_at", now);
        int rows = voucherMapper.update(null, uw);
        if (rows == 0) {
            throw new BusinessException("核销失败:餐券已被核销或已失效");
        }
        MealVoucher updated = voucherMapper.selectById(v.getId());
        return toPreview(updated);
    }

    // ==================== 作废 ====================

    @Transactional
    public void voidVoucher(Long storeId, Long voucherId, Long operatorId,
                            boolean admin, String reason) {
        MealVoucher v = voucherMapper.selectById(voucherId);
        if (v == null || !storeId.equals(v.getStoreId())) {
            throw new BusinessException("餐券不存在");
        }
        if (v.getStatus() != null && v.getStatus() == STATUS_REDEEMED) {
            throw new BusinessException("已核销的餐券不可作废");
        }
        if (v.getStatus() != null && v.getStatus() == STATUS_VOIDED) {
            throw new BusinessException("该餐券已作废");
        }
        if (!admin) {
            if (operatorId == null || !operatorId.equals(v.getIssuerId())) {
                throw new SecurityException("只能作废自己派发的餐券");
            }
            if (!hasPermission(storeId, operatorId, MealVoucherStaff.PERM_ISSUE)) {
                throw new SecurityException("无餐券派发权限");
            }
        }
        if (v.getExpireAt() != null && v.getExpireAt().isBefore(LocalDateTime.now())) {
            throw new BusinessException("已过期的餐券无需作废");
        }
        LocalDateTime now = LocalDateTime.now();
        UpdateWrapper<MealVoucher> uw = new UpdateWrapper<MealVoucher>()
                .eq("id", voucherId)
                .eq("store_id", storeId)
                .eq("status", STATUS_VALID)
                .set("status", STATUS_VOIDED)
                .set("voided_by_id", operatorId)
                .set("voided_at", now)
                .set("void_reason", reason)
                .set("updated_at", now);
        int rows = voucherMapper.update(null, uw);
        if (rows == 0) {
            throw new BusinessException("作废失败,餐券状态已变更");
        }
    }

    // ==================== 管理端记录 / 统计 / 导出 ====================

    public IPage<MealVoucher> adminRecords(Long storeId, Long issuerId, Integer status,
                                           LocalDate startDate, LocalDate endDate,
                                           String keyword, int page, int size) {
        LambdaQueryWrapper<MealVoucher> w = new LambdaQueryWrapper<MealVoucher>()
                .eq(MealVoucher::getStoreId, storeId);
        if (issuerId != null) w.eq(MealVoucher::getIssuerId, issuerId);
        if (status != null) w.eq(MealVoucher::getStatus, status);
        if (startDate != null) w.ge(MealVoucher::getCreatedAt, startDate.atStartOfDay());
        if (endDate != null) w.lt(MealVoucher::getCreatedAt, endDate.plusDays(1).atStartOfDay());
        if (keyword != null && !keyword.isBlank()) {
            String kw = keyword.trim();
            w.and(q -> q.like(MealVoucher::getVoucherNo, kw)
                    .or().like(MealVoucher::getIssuerName, kw));
        }
        w.orderByDesc(MealVoucher::getId);
        return voucherMapper.selectPage(new Page<>(page, size), w);
    }

    /** 按员工统计派发/核销 */
    public List<Map<String, Object>> adminStats(Long storeId, LocalDate startDate, LocalDate endDate) {
        StringBuilder sql = new StringBuilder(
                "SELECT issuer_id, MAX(issuer_name) AS issuer_name, " +
                "COUNT(*) AS issue_count, " +
                "COALESCE(SUM(people_count),0) AS issue_people, " +
                "SUM(CASE WHEN status=1 THEN 1 ELSE 0 END) AS redeem_count, " +
                "COALESCE(SUM(CASE WHEN status=1 THEN people_count ELSE 0 END),0) AS redeem_people, " +
                "SUM(CASE WHEN status=0 AND expire_at > NOW() THEN 1 ELSE 0 END) AS valid_count, " +
                "SUM(CASE WHEN status=0 AND expire_at <= NOW() THEN 1 ELSE 0 END) AS expired_count, " +
                "SUM(CASE WHEN status=2 THEN 1 ELSE 0 END) AS void_count " +
                "FROM meal_voucher WHERE store_id = ? AND is_deleted = 0 ");
        List<Object> args = new ArrayList<>();
        args.add(storeId);
        if (startDate != null) {
            sql.append("AND created_at >= ? ");
            args.add(startDate.atStartOfDay());
        }
        if (endDate != null) {
            sql.append("AND created_at < ? ");
            args.add(endDate.plusDays(1).atStartOfDay());
        }
        sql.append("GROUP BY issuer_id ORDER BY issue_count DESC, issuer_id ASC");
        return jdbcTemplate.query(sql.toString(), (rs, rowNum) -> {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("issuerId", rs.getLong("issuer_id"));
            m.put("issuerName", rs.getString("issuer_name"));
            m.put("issueCount", rs.getLong("issue_count"));
            m.put("issuePeople", rs.getLong("issue_people"));
            m.put("redeemCount", rs.getLong("redeem_count"));
            m.put("redeemPeople", rs.getLong("redeem_people"));
            m.put("validCount", rs.getLong("valid_count"));
            m.put("expiredCount", rs.getLong("expired_count"));
            m.put("voidCount", rs.getLong("void_count"));
            return m;
        }, args.toArray());
    }

    /** 导出派发/核销记录 CSV(UTF-8 BOM) */
    public byte[] exportRecords(Long storeId, Long issuerId, Integer status,
                                LocalDate startDate, LocalDate endDate, String keyword) {
        LambdaQueryWrapper<MealVoucher> w = new LambdaQueryWrapper<MealVoucher>()
                .eq(MealVoucher::getStoreId, storeId);
        if (issuerId != null) w.eq(MealVoucher::getIssuerId, issuerId);
        if (status != null) w.eq(MealVoucher::getStatus, status);
        if (startDate != null) w.ge(MealVoucher::getCreatedAt, startDate.atStartOfDay());
        if (endDate != null) w.lt(MealVoucher::getCreatedAt, endDate.plusDays(1).atStartOfDay());
        if (keyword != null && !keyword.isBlank()) {
            String kw = keyword.trim();
            w.and(q -> q.like(MealVoucher::getVoucherNo, kw)
                    .or().like(MealVoucher::getIssuerName, kw));
        }
        w.orderByDesc(MealVoucher::getId);
        List<MealVoucher> list = voucherMapper.selectList(w);

        StringBuilder sb = new StringBuilder();
        sb.append('\ufeff');
        sb.append("券码,派发人,人数,状态,有效期,派发时间,核销人,核销时间,作废原因,备注\n");
        LocalDateTime now = LocalDateTime.now();
        for (MealVoucher v : list) {
            sb.append(csv(v.getVoucherNo())).append(',');
            sb.append(csv(v.getIssuerName())).append(',');
            sb.append(v.getPeopleCount() == null ? 0 : v.getPeopleCount()).append(',');
            sb.append(csv(statusText(v, now))).append(',');
            sb.append(csv(fmt(v.getExpireAt()))).append(',');
            sb.append(csv(fmt(v.getCreatedAt()))).append(',');
            sb.append(csv(v.getRedeemedByName())).append(',');
            sb.append(csv(fmt(v.getRedeemedAt()))).append(',');
            sb.append(csv(v.getVoidReason())).append(',');
            sb.append(csv(v.getRemark())).append('\n');
        }
        return sb.toString().getBytes(StandardCharsets.UTF_8);
    }

    // ==================== 内部方法 ====================

    /**
     * 解析券码:支持签名 OCR 载荷(JSON)或手动输入的明文券码。
     * 签名载荷会校验 HMAC 签名与门店归属,防止伪造。
     */
    private MealVoucher resolveVoucher(Long storeId, String code) {
        if (code == null || code.isBlank()) {
            throw new BusinessException("请提供券码");
        }
        String c = code.trim();
        MealVoucher v;
        if (c.startsWith("{")) {
            JsonNode node;
            try {
                node = objectMapper.readTree(c);
            } catch (Exception e) {
                throw new BusinessException("二维码内容无法识别");
            }
            String no = textOf(node, "no");
            Long sid = longOf(node, "sid");
            Long vid = longOf(node, "vid");
            long exp = longOf(node, "exp") == null ? 0L : longOf(node, "exp");
            String sign = textOf(node, "sign");
            if (no == null || sid == null || vid == null || sign == null) {
                throw new BusinessException("二维码内容不完整");
            }
            if (!jwtTokenProvider.verifyVoucherSign(no, sid, vid, exp, sign)) {
                throw new BusinessException("二维码无效或已被篡改");
            }
            if (!storeId.equals(sid)) {
                throw new BusinessException("该餐券不属于本食堂");
            }
            v = voucherMapper.selectById(vid);
            if (v == null || !storeId.equals(v.getStoreId())
                    || (v.getIsDeleted() != null && v.getIsDeleted() == 1)) {
                throw new BusinessException("餐券不存在");
            }
            if (!no.equals(v.getVoucherNo())) {
                throw new BusinessException("二维码与餐券不匹配");
            }
        } else {
            v = voucherMapper.selectOne(new LambdaQueryWrapper<MealVoucher>()
                    .eq(MealVoucher::getStoreId, storeId)
                    .eq(MealVoucher::getVoucherNo, c)
                    .last("LIMIT 1"));
            if (v == null) {
                throw new BusinessException("餐券不存在");
            }
        }
        return v;
    }

    private Map<String, Object> toPreview(MealVoucher v) {
        LocalDateTime now = LocalDateTime.now();
        boolean expired = v.getExpireAt() != null && v.getExpireAt().isBefore(now);
        boolean canRedeem = v.getStatus() != null && v.getStatus() == STATUS_VALID && !expired;
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("id", v.getId());
        m.put("voucherNo", v.getVoucherNo());
        m.put("issuerId", v.getIssuerId());
        m.put("issuerName", v.getIssuerName());
        m.put("peopleCount", v.getPeopleCount());
        m.put("status", v.getStatus());
        m.put("statusText", statusText(v, now));
        m.put("expireAt", v.getExpireAt());
        m.put("redeemedByName", v.getRedeemedByName());
        m.put("redeemedAt", v.getRedeemedAt());
        m.put("voidReason", v.getVoidReason());
        m.put("createdAt", v.getCreatedAt());
        m.put("canRedeem", canRedeem);
        return m;
    }

    private String statusText(MealVoucher v, LocalDateTime now) {
        int status = v.getStatus() == null ? STATUS_VALID : v.getStatus();
        if (status == STATUS_REDEEMED) return "已核销";
        if (status == STATUS_VOIDED) return "已作废";
        if (v.getExpireAt() != null && v.getExpireAt().isBefore(now)) return "已过期";
        return "有效";
    }

    private String generateVoucherNo() {
        for (int i = 0; i < 6; i++) {
            String no = "V" + LocalDateTime.now().format(VOUCHER_NO_FMT) + randomCode(5);
            Long c = voucherMapper.selectCount(new LambdaQueryWrapper<MealVoucher>()
                    .eq(MealVoucher::getVoucherNo, no));
            if (c == null || c == 0) return no;
        }
        // 极端情况兜底:时间戳 + 更长的随机串
        return "V" + System.currentTimeMillis() + randomCode(8);
    }

    /** 去掉易混淆字符(0/O/1/I)的随机码 */
    private String randomCode(int len) {
        String chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
        StringBuilder sb = new StringBuilder(len);
        for (int i = 0; i < len; i++) {
            sb.append(chars.charAt(random.nextInt(chars.length())));
        }
        return sb.toString();
    }

    private String readConfig(Long storeId, String key, String def) {
        if (storeId != null) {
            try {
                List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                        "SELECT config_value FROM store_config WHERE store_id = ? AND config_key = ?",
                        storeId, key);
                if (!rows.isEmpty()) {
                    Object v = rows.get(0).get("config_value");
                    if (v != null && !String.valueOf(v).isBlank()) return String.valueOf(v);
                }
            } catch (Exception ignored) {
                // store_config 不存在时忽略,回退全局
            }
        }
        try {
            List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                    "SELECT config_value FROM sys_config WHERE config_key = ?", key);
            if (!rows.isEmpty()) {
                Object v = rows.get(0).get("config_value");
                if (v != null && !String.valueOf(v).isBlank()) return String.valueOf(v);
            }
        } catch (Exception ignored) {
            // 忽略
        }
        return def;
    }

    private void upsertStoreConfig(Long storeId, String key, String value) {
        int updated = jdbcTemplate.update(
                "UPDATE store_config SET config_value = ? WHERE store_id = ? AND config_key = ?",
                value, storeId, key);
        if (updated == 0) {
            jdbcTemplate.update(
                    "INSERT INTO store_config (store_id, config_key, config_value) VALUES (?, ?, ?)",
                    storeId, key, value);
        }
    }

    private int parseInt(String v, int def) {
        try {
            return Integer.parseInt(v.trim());
        } catch (Exception e) {
            return def;
        }
    }

    private double parseDouble(String v, double def) {
        try {
            return Double.parseDouble(v.trim());
        } catch (Exception e) {
            return def;
        }
    }

    private double clamp01(double v) {
        if (v < 0) return 0;
        if (v > 1) return 1;
        return v;
    }

    private double clamp(double v, double min, double max) {
        if (v < min) return min;
        if (v > max) return max;
        return v;
    }

    private String toJson(Map<String, Object> map) {
        try {
            return objectMapper.writeValueAsString(map);
        } catch (Exception e) {
            throw new BusinessException("生成二维码内容失败");
        }
    }

    private String textOf(JsonNode node, String field) {
        JsonNode n = node.get(field);
        return n == null || n.isNull() ? null : n.asText();
    }

    private Long longOf(JsonNode node, String field) {
        JsonNode n = node.get(field);
        return n == null || n.isNull() ? null : n.asLong();
    }

    private String fmt(LocalDateTime t) {
        return t == null ? "" : t.format(DATE_TIME_FMT);
    }

    private String csv(String v) {
        if (v == null) return "";
        if (v.startsWith("=") || v.startsWith("+") || v.startsWith("-") || v.startsWith("@")) {
            v = "'" + v;
        }
        if (v.contains(",") || v.contains("\"") || v.contains("\n") || v.contains("\r")) {
            return "\"" + v.replace("\"", "\"\"") + "\"";
        }
        return v;
    }
}
