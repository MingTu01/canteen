package com.example.canteen.security;

import com.example.canteen.entity.Admin;
import com.example.canteen.entity.Employee;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.JwtParser;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import javax.crypto.SecretKey;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.util.Date;
import java.util.HashMap;
import java.util.Map;
import java.util.UUID;

@Component
public class JwtTokenProvider {
    /** A6:复用 JwtConfig 中已定义的 jwtSecretKey Bean,避免每次重新生成 SecretKey */
    private final SecretKey secretKey;
    private final JwtParser jwtParser;

    @Value("${jwt.expiration}")
    private Long expiration;

    /** 员工 token 过期时间(默认 30 天),H5 长期登录不失效 */
    @Value("${jwt.employee-expiration:2592000000}")
    private Long employeeExpiration;

    /** 终端 token 过期时间(默认 30 天,配合 refreshTerminalToken 滚动续期;泄露后风险窗口大幅缩短)。
     *  终端每次请求都会惰性检查绑定时长并提前刷新 token(terminal/src/api/index.ts maybeRefreshToken),
     *  在线终端远早于 30 天即完成滚动续期,不会失绑;仅连续离线超 30 天的终端需人工重新绑定。 */
    @Value("${jwt.terminal-expiration:2592000000}")
    private Long terminalExpiration;

    public JwtTokenProvider(SecretKey jwtSecretKey, JwtParser jwtParser) {
        this.secretKey = jwtSecretKey;
        this.jwtParser = jwtParser;
    }

    public String generateToken(Admin admin) {
        Map<String, Object> claims = new HashMap<>();
        claims.put("id", admin.getId());
        claims.put("username", admin.getUsername());
        claims.put("name", admin.getName());
        claims.put("storeId", admin.getStoreId());
        claims.put("role", admin.getRole());

        return Jwts.builder()
                .claims(claims)
                .subject(admin.getUsername())
                .id(UUID.randomUUID().toString())
                .issuedAt(new Date())
                .expiration(new Date(System.currentTimeMillis() + expiration))
                .signWith(secretKey)
                .compact();
    }

    public String generateEmployeeToken(Employee employee) {
        Map<String, Object> claims = new HashMap<>();
        claims.put("id", employee.getId());
        claims.put("cardNo", employee.getCardNo());
        claims.put("name", employee.getName());
        claims.put("storeId", employee.getStoreId());
        claims.put("departmentId", employee.getDepartmentId());
        claims.put("balance", employee.getBalance());
        claims.put("role", 0);
        // 会话代数:退出/换号重绑时+1,Filter 校验 sg 与当前值一致才放行,实现跨端同步注销
        claims.put("sg", employee.getSessionGeneration() == null ? 1L : employee.getSessionGeneration());
        // 首次签发时间(毫秒),滑动续期时据此计算 90 天绝对过期上限
        claims.put("origIat", System.currentTimeMillis());

        return Jwts.builder()
                .claims(claims)
                .subject(employee.getCardNo())
                .id(UUID.randomUUID().toString())
                .issuedAt(new Date())
                .expiration(new Date(System.currentTimeMillis() + employeeExpiration))
                .signWith(secretKey)
                .compact();
    }

    public Map<String, Object> validateToken(String token) {
        return jwtParser.parseSignedClaims(token).getPayload();
    }

    /**
     * 生成员工身份二维码签名(HMAC-SHA256),取 hex 前 32 位(128 bit)。
     * 签名内容:cardNo|storeId|employeeId|expire
     * 复用 jwt secretKey 作为 HMAC 密钥。
     * 128 bit 截断显著高于 64 bit,可抵抗离线碰撞/猜测攻击(二维码仅身份用途,足够)。
     */
    public String generateQrcodeSign(String cardNo, Long storeId, Long employeeId, long expire) {
        String data = cardNo + "|" + storeId + "|" + employeeId + "|" + expire;
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secretKey.getEncoded(), "HmacSHA256"));
            byte[] raw = mac.doFinal(data.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            for (byte b : raw) {
                sb.append(String.format("%02x", b));
            }
            return sb.substring(0, 32);
        } catch (Exception e) {
            throw new RuntimeException("生成二维码签名失败", e);
        }
    }

    /**
     * 校验员工身份二维码签名是否一致(不校验过期,由调用方校验 expire)。
     * 使用 MessageDigest.isEqual 做常量时间比较,防止时序攻击。
     */
    public boolean verifyQrcodeSign(String cardNo, Long storeId, Long employeeId, long expire, String sign) {
        if (sign == null || sign.isEmpty()) return false;
        String expected = generateQrcodeSign(cardNo, storeId, employeeId, expire);
        return java.security.MessageDigest.isEqual(expected.getBytes(), sign.getBytes());
    }

    /**
     * 生成餐券二维码签名(HMAC-SHA256,hex 前 32 位)。
     * 签名内容:voucherNo|storeId|voucherId|expire
     */
    public String generateVoucherSign(String voucherNo, Long storeId, Long voucherId, long expire) {
        String data = voucherNo + "|" + storeId + "|" + voucherId + "|" + expire;
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secretKey.getEncoded(), "HmacSHA256"));
            byte[] raw = mac.doFinal(data.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            for (byte b : raw) {
                sb.append(String.format("%02x", b));
            }
            return sb.substring(0, 32);
        } catch (Exception e) {
            throw new RuntimeException("生成餐券签名失败", e);
        }
    }

    /** 校验餐券二维码签名(常量时间比较,过期时间由调用方校验) */
    public boolean verifyVoucherSign(String voucherNo, Long storeId, Long voucherId, long expire, String sign) {
        if (sign == null || sign.isEmpty()) return false;
        String expected = generateVoucherSign(voucherNo, storeId, voucherId, expire);
        return java.security.MessageDigest.isEqual(expected.getBytes(), sign.getBytes());
    }

    /**
     * 生成终端(X86 设备)专用 token。
     * role=3 表示终端身份,storeId 锁定,不具备管理权限,只能访问门店公开数据(菜单/订单创建/取餐)。
     */
    public String generateTerminalToken(Long storeId, String storeName, String deviceLabel) {
        Map<String, Object> claims = new HashMap<>();
        claims.put("storeId", storeId);
        claims.put("storeName", storeName);
        claims.put("role", 3);
        claims.put("deviceLabel", deviceLabel == null ? "" : deviceLabel);

        return Jwts.builder()
                .claims(claims)
                .subject("terminal-store-" + storeId)
                .id(UUID.randomUUID().toString())
                .issuedAt(new Date())
                .expiration(new Date(System.currentTimeMillis() + terminalExpiration))
                .signWith(secretKey)
                .compact();
    }

    /**
     * 刷新终端 token:用当前有效的终端 token 换取新 token(滚动续期)。
     * 新 token 的 storeId/storeName/deviceLabel 与原 token 一致,过期时间重新计算。
     * 用于 token 即将过期前主动续期,避免终端频繁失绑。
     */
    public String refreshTerminalToken(Long storeId, String storeName, String deviceLabel) {
        return generateTerminalToken(storeId, storeName, deviceLabel);
    }

    /**
     * 滑动续期:用当前有效 token 的 claims 换取新 token。
     * 新 token 的过期时间根据 role 重新计算(admin 24h / employee 30d / terminal 30d)。
     * 用于 JwtAuthenticationFilter 中自动续期,避免活跃用户被登出。
     *
     * 员工(role=0)为无限滑动续期:只要账号未退出/换绑则永远不失效,满足微信内长期免登需求。
     * 终端(role=3)不设绝对上限:绑定制凭证,可随时解绑/重绑,离线超期仅需人工重新绑定,不涉及账号安全。
     */
    public String renewToken(Map<String, Object> oldClaims) {
        Integer role = oldClaims.get("role") instanceof Number n ? n.intValue() : null;
        long now = System.currentTimeMillis();
        long ttl = switch (role == null ? -1 : role) {
            case 0 -> employeeExpiration;   // 员工
            case 3 -> terminalExpiration;   // 终端
            default -> expiration;           // 管理员(1=超管, 2=门店管理员)
        };
        long expMs = now + ttl;
        // 复用原 claims,但更新 jti/iat/exp
        Map<String, Object> claims = new HashMap<>(oldClaims);
        claims.remove("exp");
        claims.remove("iat");
        claims.remove("jti");
        // 员工 token:保留 origIat 记录首次签发时间，但不做绝对过期上限校验，实现永不自动失效
        if (role != null && role == 0) {
            long origIat = readOrigIatMs(oldClaims);
            // 回写 origIat(旧 token 无该 claim 时按 iat 补写)，格式对齐无需删除改结构
            claims.put("origIat", origIat);
        }
        String subject = oldClaims.get("sub") == null ? "renewed" : oldClaims.get("sub").toString();
        return Jwts.builder()
                .claims(claims)
                .subject(subject)
                .id(UUID.randomUUID().toString())
                .issuedAt(new Date())
                .expiration(new Date(expMs))
                .signWith(secretKey)
                .compact();
    }

    /**
     * 读取员工 token 的首次签发时间(毫秒)。
     * 兼容旧 token 无 origIat claim 的场景:缺失时退回用旧 token 的 iat 作为 origIat。
     */
    private long readOrigIatMs(Map<String, Object> claims) {
        Object origIat = claims.get("origIat");
        if (origIat instanceof Number num) {
            return num.longValue();
        }
        if (origIat instanceof Date date) {
            return date.getTime();
        }
        Object iat = claims.get("iat");
        if (iat instanceof Date date) {
            return date.getTime();
        }
        if (iat instanceof Number num) {
            return num.longValue();
        }
        // 极端情况两者皆无(不应发生):按当前时间计,即本次续期起算 90 天上限
        return System.currentTimeMillis();
    }

    /** 获取指定 role 的 token TTL(毫秒),供 Filter 判断是否需要续期 */
    public long getTtlByRole(Integer role) {
        return switch (role == null ? -1 : role) {
            case 0 -> employeeExpiration;
            case 3 -> terminalExpiration;
            default -> expiration;
        };
    }
}
