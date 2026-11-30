import { get, post } from './index'
import type { PageResult } from './types'

/** 门店餐券配置 */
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

/** 当前员工餐券权限 */
export interface VoucherPermissions {
  canIssue: boolean
  canVerify: boolean
  config: VoucherConfig
}

/** 派发结果(含二维码载荷与合成所需配置) */
export interface VoucherIssueResult {
  id: number
  voucherNo: string
  peopleCount: number
  expireAt: string
  payload: string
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

/** 餐券记录 */
export interface VoucherRecord {
  id: number
  voucherNo: string
  issuerId: number
  issuerName: string
  peopleCount: number
  status: number
  expireAt: string
  redeemedByName?: string
  redeemedAt?: string
  voidReason?: string
  remark?: string
  createdAt: string
}

/** 核销预览 */
export interface VoucherPreview {
  id: number
  voucherNo: string
  issuerId: number
  issuerName: string
  peopleCount: number
  status: number
  statusText: string
  expireAt: string
  redeemedByName?: string
  redeemedAt?: string
  voidReason?: string
  createdAt: string
  canRedeem: boolean
}

export function getMyVoucherPermissions(): Promise<VoucherPermissions> {
  return get<VoucherPermissions>('/voucher/my-permissions')
}

export function issueVoucher(data: {
  peopleCount: number
  expireAt?: string
  remark?: string
}): Promise<VoucherIssueResult> {
  return post<VoucherIssueResult>('/voucher/issue', data)
}

export function getMyIssued(params: {
  status?: number
  /** 只查某个自然日(yyyy-MM-dd),不传为全部 */
  date?: string
  page?: number
  size?: number
}): Promise<PageResult<VoucherRecord>> {
  return get<PageResult<VoucherRecord>>('/voucher/my-issued', { params })
}

export function voidVoucher(id: number, reason?: string): Promise<void> {
  return post<void>(`/voucher/${id}/void`, null, { params: { reason } })
}

export function oneVoucherPayload(id: number): Promise<VoucherIssueResult> {
  return get<VoucherIssueResult>(`/voucher/${id}/regen`)
}

export function verifyVoucher(code: string): Promise<VoucherPreview> {
  return post<VoucherPreview>('/voucher/verify', { code })
}

export function redeemVoucher(code: string): Promise<VoucherPreview> {
  return post<VoucherPreview>('/voucher/redeem', { code })
}

/** 当天核销记录(按派发员汇总人数) */
export interface VoucherDailyGroup {
  issuerName: string
  people: number
  count: number
}

export interface VoucherDailyRecord {
  voucherNo: string
  issuerName: string
  peopleCount: number
  redeemedByName?: string
  redeemedAt?: string
}

export interface VoucherDailySummary {
  date: string
  totalPeople: number
  totalCount: number
  groups: VoucherDailyGroup[]
  records: VoucherDailyRecord[]
}

export function getDailyRedeemRecords(date?: string): Promise<VoucherDailySummary> {
  return get<VoucherDailySummary>('/voucher/records/daily', { params: date ? { date } : {} })
}
