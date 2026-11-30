package com.example.canteen.controller;

import com.example.canteen.dto.ApiResponse;
import com.example.canteen.dto.MealVoucherIssueDTO;
import com.example.canteen.dto.MealVoucherRedeemDTO;
import com.example.canteen.entity.Employee;
import com.example.canteen.entity.MealVoucher;
import com.example.canteen.entity.MealVoucherStaff;
import com.example.canteen.exception.SecurityException;
import com.example.canteen.mapper.EmployeeMapper;
import com.example.canteen.security.SecurityContext;
import com.example.canteen.service.MealVoucherService;
import com.baomidou.mybatisplus.core.metadata.IPage;
import org.springframework.web.bind.annotation.*;

import java.time.LocalDate;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * H5 员工端餐券接口(派发/核销/我的派发)。
 * 鉴权:员工 Cookie;权限:meal_voucher_staff 派发/核销开关。
 */
@RestController
@RequestMapping("/api/voucher")
public class MealVoucherController {

    private final MealVoucherService voucherService;
    private final EmployeeMapper employeeMapper;

    public MealVoucherController(MealVoucherService voucherService, EmployeeMapper employeeMapper) {
        this.voucherService = voucherService;
        this.employeeMapper = employeeMapper;
    }

    /** 当前员工餐券权限 + 门店配置(用于 H5 首页入口与派发页) */
    @GetMapping("/my-permissions")
    public ApiResponse<Map<String, Object>> myPermissions() {
        Employee emp = currentEmployee();
        Long storeId = emp.getStoreId();
        Map<String, Object> cfg = voucherService.getConfig(storeId);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("canIssue", voucherService.hasPermission(storeId, emp.getId(), MealVoucherStaff.PERM_ISSUE));
        result.put("canVerify", voucherService.hasPermission(storeId, emp.getId(), MealVoucherStaff.PERM_VERIFY));
        result.put("config", cfg);
        return ApiResponse.success(result);
    }

    /** 派发餐券 */
    @PostMapping("/issue")
    public ApiResponse<Map<String, Object>> issue(@RequestBody MealVoucherIssueDTO dto) {
        Employee emp = currentEmployee();
        return ApiResponse.success(voucherService.issue(emp.getStoreId(), emp.getId(), dto));
    }

    /** 我的派发记录 */
    @GetMapping("/my-issued")
    public ApiResponse<Map<String, Object>> myIssued(
            @RequestParam(required = false) Integer status,
            @RequestParam(required = false) @org.springframework.format.annotation.DateTimeFormat(iso = org.springframework.format.annotation.DateTimeFormat.ISO.DATE) LocalDate date,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int size) {
        Employee emp = currentEmployee();
        IPage<MealVoucher> p = voucherService.myIssued(emp.getStoreId(), emp.getId(), status, date, page, size);
        return ApiResponse.page(p.getRecords(), p.getTotal(), (int) p.getCurrent(), (int) p.getSize());
    }

    /** 重发:重新生成自己券的二维码载荷(用于再次合成图片) */
    @GetMapping("/{id}/regen")
    public ApiResponse<Map<String, Object>> regen(@PathVariable Long id) {
        Employee emp = currentEmployee();
        return ApiResponse.success(voucherService.regeneratePayload(emp.getStoreId(), emp.getId(), id));
    }

    /** 派发员作废自己的餐券 */
    @PostMapping("/{id}/void")
    public ApiResponse<Void> voidVoucher(@PathVariable Long id,
                                         @RequestParam(required = false) String reason) {
        Employee emp = currentEmployee();
        voucherService.voidVoucher(emp.getStoreId(), id, emp.getId(), false, reason);
        return ApiResponse.success(null);
    }

    /** 扫码/手输预览券信息(核销确认前展示派发人、人数) */
    @PostMapping("/verify")
    public ApiResponse<Map<String, Object>> verify(@RequestBody MealVoucherRedeemDTO dto) {
        Employee emp = currentEmployee();
        if (!voucherService.hasPermission(emp.getStoreId(), emp.getId(), MealVoucherStaff.PERM_VERIFY)) {
            throw new SecurityException("无餐券核销权限");
        }
        return ApiResponse.success(voucherService.verify(emp.getStoreId(), dto.getCode()));
    }

    /** 核销记录:按天汇总(不传日期默认今天) */
    @GetMapping("/records/daily")
    public ApiResponse<Map<String, Object>> dailyRecords(@RequestParam(required = false) String date) {
        Employee emp = currentEmployee();
        if (!voucherService.hasPermission(emp.getStoreId(), emp.getId(), MealVoucherStaff.PERM_VERIFY)) {
            throw new SecurityException("无餐券核销权限");
        }
        LocalDate d = (date == null || date.isBlank()) ? null : LocalDate.parse(date);
        return ApiResponse.success(voucherService.dailyRedeemRecords(emp.getStoreId(), d));
    }

    /** 确认核销 */
    @PostMapping("/redeem")
    public ApiResponse<Map<String, Object>> redeem(@RequestBody MealVoucherRedeemDTO dto) {
        Employee emp = currentEmployee();
        return ApiResponse.success(voucherService.redeem(emp.getStoreId(), emp.getId(), dto.getCode()));
    }

    private Employee currentEmployee() {
        Long employeeId = SecurityContext.currentEmployeeId();
        if (employeeId == null) {
            throw new SecurityException("无法验证员工身份");
        }
        Employee emp = employeeMapper.selectById(employeeId);
        if (emp == null || emp.getStoreId() == null) {
            throw new SecurityException("无法验证员工身份");
        }
        return emp;
    }
}
