package com.example.canteen.controller;

import com.baomidou.mybatisplus.core.metadata.IPage;
import com.example.canteen.annotation.OperationLog;
import com.example.canteen.dto.ApiResponse;
import com.example.canteen.dto.MealVoucherConfigDTO;
import com.example.canteen.entity.MealVoucher;
import com.example.canteen.exception.SecurityException;
import com.example.canteen.security.SecurityContext;
import com.example.canteen.service.MealVoucherService;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * 管理后台餐券管理接口:配置、派发员/核销员权限、记录、统计、导出。
 * 权限:超管/门店管理员/店长;配置与权限维护限超管/门店管理员。
 */
@RestController
@RequestMapping("/api/admin/voucher")
public class MealVoucherAdminController {

    private final MealVoucherService voucherService;

    public MealVoucherAdminController(MealVoucherService voucherService) {
        this.voucherService = voucherService;
    }

    /** 读取门店餐券配置 */
    @GetMapping("/config")
    public ApiResponse<Map<String, Object>> getConfig(@RequestParam Long storeId) {
        checkView(storeId);
        return ApiResponse.success(voucherService.getConfig(storeId));
    }

    /** 保存门店餐券配置 */
    @OperationLog(value = "更新餐券配置", detail = "'门店 ' + #storeId")
    @PutMapping("/config")
    public ApiResponse<Void> saveConfig(@RequestParam Long storeId,
                                        @RequestBody MealVoucherConfigDTO dto) {
        checkManage(storeId);
        voucherService.saveConfig(storeId, dto);
        return ApiResponse.success(null);
    }

    /** 派发员/核销员列表 */
    @GetMapping("/staff")
    public ApiResponse<List<Map<String, Object>>> listStaff(@RequestParam Long storeId) {
        checkView(storeId);
        return ApiResponse.success(voucherService.listStaff(storeId));
    }

    /** 添加派发员/核销员(permissionType:1 派发 2 核销) */
    @OperationLog(value = "添加餐券人员权限", detail = "'门店 ' + #storeId + ' 员工 ' + #body.employeeId")
    @PostMapping("/staff")
    public ApiResponse<Void> addStaff(@RequestParam Long storeId,
                                      @RequestBody Map<String, Object> body) {
        checkManage(storeId);
        Long employeeId = body.get("employeeId") == null ? null : Long.valueOf(body.get("employeeId").toString());
        Integer permissionType = body.get("permissionType") == null ? null
                : Integer.valueOf(body.get("permissionType").toString());
        voucherService.addStaff(storeId, employeeId, permissionType);
        return ApiResponse.success(null);
    }

    /** 移除派发员/核销员 */
    @OperationLog(value = "移除餐券人员权限", detail = "'门店 ' + #storeId + ' 员工 ' + #employeeId")
    @DeleteMapping("/staff")
    public ApiResponse<Void> removeStaff(@RequestParam Long storeId,
                                         @RequestParam Long employeeId,
                                         @RequestParam Integer permissionType) {
        checkManage(storeId);
        voucherService.removeStaff(storeId, employeeId, permissionType);
        return ApiResponse.success(null);
    }

    /** 搜索门店员工(添加权限弹窗用) */
    @GetMapping("/employees")
    public ApiResponse<List<Map<String, Object>>> searchEmployees(@RequestParam Long storeId,
                                                                  @RequestParam(required = false) String keyword) {
        checkManage(storeId);
        return ApiResponse.success(voucherService.searchEmployees(storeId, keyword));
    }

    /** 派发/核销记录(分页) */
    @GetMapping("/records")
    public ApiResponse<Map<String, Object>> records(
            @RequestParam Long storeId,
            @RequestParam(required = false) Long issuerId,
            @RequestParam(required = false) Integer status,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate startDate,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate endDate,
            @RequestParam(required = false) String keyword,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int size) {
        checkView(storeId);
        IPage<MealVoucher> p = voucherService.adminRecords(storeId, issuerId, status, startDate, endDate, keyword, page, size);
        return ApiResponse.page(p.getRecords(), p.getTotal(), (int) p.getCurrent(), (int) p.getSize());
    }

    /** 按员工统计派发/核销 */
    @GetMapping("/stats")
    public ApiResponse<List<Map<String, Object>>> stats(
            @RequestParam Long storeId,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate startDate,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate endDate) {
        checkView(storeId);
        return ApiResponse.success(voucherService.adminStats(storeId, startDate, endDate));
    }

    /** 导出记录 CSV */
    @GetMapping("/export")
    public ResponseEntity<byte[]> export(
            @RequestParam Long storeId,
            @RequestParam(required = false) Long issuerId,
            @RequestParam(required = false) Integer status,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate startDate,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate endDate,
            @RequestParam(required = false) String keyword) {
        checkView(storeId);
        byte[] bytes = voucherService.exportRecords(storeId, issuerId, status, startDate, endDate, keyword);
        String filename = "meal-voucher-" + storeId + "-" + System.currentTimeMillis() + ".csv";
        return ResponseEntity.ok()
                .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=\"" + filename + "\"")
                .contentType(MediaType.parseMediaType("text/csv; charset=UTF-8"))
                .contentLength(bytes.length)
                .body(bytes);
    }

    /** 管理员作废餐券 */
    @OperationLog(value = "作废餐券", detail = "'门店 ' + #storeId + ' 餐券 ' + #id")
    @PostMapping("/{id}/void")
    public ApiResponse<Void> voidVoucher(@PathVariable Long id,
                                         @RequestParam Long storeId,
                                         @RequestParam(required = false) String reason) {
        checkManage(storeId);
        voucherService.voidVoucher(storeId, id, SecurityContext.currentAdminId(), true, reason);
        return ApiResponse.success(null);
    }

    /** 查看类权限:超管/门店管理员/店长 */
    private void checkView(Long storeId) {
        if (!SecurityContext.hasAnyRole(SecurityContext.ROLE_SUPER_ADMIN, SecurityContext.ROLE_STORE_ADMIN,
                SecurityContext.ROLE_STORE_MANAGER)) {
            throw new SecurityException("无权访问餐券管理");
        }
        SecurityContext.checkStoreAccess(storeId);
    }

    /** 配置/权限维护:超管/门店管理员 */
    private void checkManage(Long storeId) {
        if (!SecurityContext.hasAnyRole(SecurityContext.ROLE_SUPER_ADMIN, SecurityContext.ROLE_STORE_ADMIN)) {
            throw new SecurityException("仅超管/门店管理员可操作");
        }
        SecurityContext.checkStoreAccess(storeId);
    }
}
