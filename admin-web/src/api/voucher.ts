import api from './index'
import type { PageResult } from './types'

/** 餐券门店配置 */
export interface VoucherConfig {
  enabled: boolean
  maxPeople: number
  defaultValidDays: number
  templateImageUrl: string
  qrX: number
  qrY: number
  qrSize: number
  qrStyle: string
  qrEyeStyle: string
  qrLevel: string
  qrGradient: string
  qrGradientColor: string
  qrMargin: number
  qrDarkColor: string
  qrLightColor: string
  qrLogoUrl: string
  codeBgColor: string
  codeTextColor: string
  peopleX: number
  peopleY: number
  peopleFont: number
  peopleFontFamily: string
  peopleBold: boolean
  peopleVisible: boolean
  peopleColor: string
  peopleBgColor: string
  codeX: number
  codeY: number
  codeFont: number
  codeFontFamily: string
  codeBold: boolean
  codeVisible: boolean
}

/** 派发/核销人员权限 */
export interface VoucherStaff {
  id: number
  employeeId: number
  permissionType: number
  name: string
  cardNo: string
  phone?: string
  createdAt?: string
}

/** 餐券记录 */
export interface VoucherRecord {
  id: number
  storeId: number
  voucherNo: string
  issuerId: number
  issuerName: string
  peopleCount: number
  status: number
  expireAt: string
  redeemedById?: number
  redeemedByName?: string
  redeemedAt?: string
  voidReason?: string
  remark?: string
  createdAt: string
}

/** 员工统计 */
export interface VoucherStat {
  issuerId: number
  issuerName: string
  issueCount: number
  issuePeople: number
  redeemCount: number
  redeemPeople: number
  validCount: number
  expiredCount: number
  voidCount: number
}

export interface VoucherQuery {
  storeId: number
  issuerId?: number
  status?: number
  startDate?: string
  endDate?: string
  keyword?: string
  page?: number
  size?: number
}

export const voucherApi = {
  getConfig: (storeId: number) =>
    api.get<VoucherConfig>('/admin/voucher/config', { params: { storeId } }).then((r) => r.data),
  saveConfig: (storeId: number, data: VoucherConfig) =>
    api.put<void>('/admin/voucher/config', data, { params: { storeId } }).then((r) => r.data),
  listStaff: (storeId: number) =>
    api.get<VoucherStaff[]>('/admin/voucher/staff', { params: { storeId } }).then((r) => r.data),
  addStaff: (storeId: number, employeeId: number, permissionType: number) =>
    api.post<void>('/admin/voucher/staff', { employeeId, permissionType }, { params: { storeId } }).then((r) => r.data),
  removeStaff: (storeId: number, employeeId: number, permissionType: number) =>
    api.delete<void>('/admin/voucher/staff', { params: { storeId, employeeId, permissionType } }).then((r) => r.data),
  searchEmployees: (storeId: number, keyword?: string) =>
    api.get<Array<{ employeeId: number; name: string; cardNo: string; phone?: string }>>(
      '/admin/voucher/employees',
      { params: { storeId, keyword } },
    ).then((r) => r.data),
  records: (params: VoucherQuery) =>
    api.get<PageResult<VoucherRecord>>('/admin/voucher/records', { params }).then((r) => r.data),
  stats: (storeId: number, startDate?: string, endDate?: string) =>
    api.get<VoucherStat[]>('/admin/voucher/stats', { params: { storeId, startDate, endDate } }).then((r) => r.data),
  exportCsv: (params: Omit<VoucherQuery, 'page' | 'size'>) =>
    api.get<Blob>('/admin/voucher/export', { params, responseType: 'blob' }) as unknown as Promise<Blob>,
  voidVoucher: (storeId: number, id: number, reason?: string) =>
    api.post<void>(`/admin/voucher/${id}/void`, null, { params: { storeId, reason } }).then((r) => r.data),
}
