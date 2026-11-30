<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import {
  showSuccessToast,
  showFailToast,
  type FieldTextAlign,
} from 'vant'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { useWechat } from '@/composables/useWechat'
import { get } from '@/api'

defineOptions({ name: 'Login' })

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const brandingStore = useBrandingStore()
const { isWechat, wechatLogin, getCachedOpenid } = useWechat()

/** 是否已尝试自动微信登录(避免重入/重复跳转) */
let autoWechatAttempted = false

/** 是否显示密码 */
const showPhonePassword = ref(false)

/** 登录中 */
const loading = ref(false)

const fieldAlign: FieldTextAlign = 'left'

/** 手机号登录表单 */
const phoneForm = reactive({
  phone: '',
  password: '',
})

/** 品牌信息(从 branding store 获取) */
const branding = computed(() => brandingStore.branding)

/** 版本号 */
const version = __APP_VERSION__

/** 站点备案号(全局,未登录也可读取;开关由后台控制) */
const siteConfig = ref<{ icpEnabled: boolean; icpNumber: string } | null>(null)

// ============ 微信登录回调处理 ============
/** 微信回调处理中 */
const wechatLoading = ref(false)
/** 微信绑定弹窗 */
const showBindPopup = ref(false)
/** 微信绑定表单 */
const bindForm = reactive({
  bindToken: '',
  phone: '',
  password: '',
})
const bindSubmitting = ref(false)

/** 校验手机号格式(中国大陆:第二位 3-9) */
const validatePhone = (val: string): boolean => /^1[3-9]\d{9}$/.test(val)

/** 校验 redirect 参数,防止开放重定向(仅允许站内相对路径) */
const safeRedirect = (raw: unknown): string => {
  if (typeof raw === 'string' && raw.startsWith('/') && !raw.startsWith('//')) {
    return raw
  }
  return '/'
}

/** 手机号登录 */
const onPhoneSubmit = async (): Promise<void> => {
  // 防止 loading 期间重复提交
  if (loading.value) return
  if (!phoneForm.phone) {
    showFailToast('请输入手机号')
    return
  }
  if (!validatePhone(phoneForm.phone)) {
    showFailToast('手机号格式不正确')
    return
  }
  if (!phoneForm.password) {
    showFailToast('请输入密码')
    return
  }
  if (phoneForm.password.length < 8) {
    showFailToast('密码至少 8 位')
    return
  }

  loading.value = true
  try {
    // 微信内传入当前 openid:成功登录后自动绑定/换绑到该账号,免手动换绑
    const openid = getCachedOpenid() || undefined
    const emp = await authStore.phoneLogin(phoneForm.phone, phoneForm.password, openid)
    showSuccessToast('登录成功')
    // 拉取门店品牌信息(秒开)
    if (emp.storeId) {
      brandingStore.fetchBranding(emp.storeId).catch(() => {
        /* 忽略品牌信息拉取失败 */
      })
    }
    const redirect = safeRedirect(route.query.redirect)
    router.replace(redirect)
  } catch (e: unknown) {
    // 拦截器已 toast 提示错误消息
  } finally {
    loading.value = false
  }
}

/** 点击微信登录 */
const onWechatLogin = (): void => {
  wechatLogin()
}

/**
 * 处理微信授权回调:URL 带 code 参数时自动触发。
 * 已绑定 openid → 直接登录成功;未绑定 → 弹窗输入手机号+密码。
 */
const handleWechatCallback = async (code: string): Promise<void> => {
  wechatLoading.value = true
  try {
    const emp = await authStore.wechatLogin(code)
    showSuccessToast('微信登录成功')
    if (emp.storeId) {
      brandingStore.fetchBranding(emp.storeId).catch(() => {
        /* 忽略 */
      })
    }
    // 清除 URL 中的 code 参数,避免刷新重复触发
    router.replace('/')
  } catch (e: unknown) {
    const err = e as Error & { needBind?: boolean; bindToken?: string }
    if (err.needBind && err.bindToken) {
      // 未绑定,弹窗输入手机号+密码
      bindForm.bindToken = err.bindToken
      bindForm.phone = ''
      bindForm.password = ''
      showBindPopup.value = true
      // 清除 URL 中的 code 参数
      router.replace('/login')
    } else {
      // 其他错误由拦截器 toast 提示;同时清掉失效的 code,
      // 避免刷新/回弹后反复用同一个(已使用/过期)code 重试导致闪烁
      router.replace('/login')
    }
  } finally {
    wechatLoading.value = false
  }
}

/** 微信绑定提交 */
const onBindSubmit = async (): Promise<void> => {
  if (!bindForm.phone) {
    showFailToast('请输入手机号')
    return
  }
  if (!validatePhone(bindForm.phone)) {
    showFailToast('手机号格式不正确')
    return
  }
  if (!bindForm.password) {
    showFailToast('请输入密码')
    return
  }

  bindSubmitting.value = true
  try {
    const emp = await authStore.wechatBind(bindForm.bindToken, bindForm.phone, bindForm.password)
    showSuccessToast('绑定并登录成功')
    showBindPopup.value = false
    if (emp.storeId) {
      brandingStore.fetchBranding(emp.storeId).catch(() => {
        /* 忽略 */
      })
    }
    router.replace('/')
  } catch {
    /* 拦截器已提示 */
  } finally {
    bindSubmitting.value = false
  }
}

onMounted(() => {
  // 备案号(失败忽略,不阻塞登录)
  get<{ icpEnabled: boolean; icpNumber: string }>('/system/site')
    .then((cfg) => {
      siteConfig.value = cfg
    })
    .catch(() => {})
  // 如果已经登录,跳首页(路由守卫也会处理,这里双保险)
  if (authStore.isLoggedIn) {
    router.replace('/')
    return
  }
  // 微信授权回调:URL query 带 code 参数
  const code = route.query.code
  if (typeof code === 'string' && code.length > 0) {
    handleWechatCallback(code)
    return
  }
  // 微信内自动静默登录:打开页面即尝试用 openid 登录,无需点击。
  // 排除条件:非微信 / 本次会话已主动退出(避免退出后被弹回原账号) /
  //          本会话已自动尝试过(标记存于 sessionStorage,跨组件重挂载保持,
  //          防止 401→回到登录页→再次跳授权 的死循环闪烁)。
  if (
    isWechat &&
    !autoWechatAttempted &&
    !authStore.isAutoAuthSuppressed() &&
    !authStore.isWechatAutoAttempted()
  ) {
    autoWechatAttempted = true
    authStore.markWechatAutoAttempted()
    wechatLogin()
  }
})
</script>

<template>
  <div class="login-page">
    <!-- 顶部品牌区 -->
    <div class="login-page__header pt-safe">
      <div class="login-page__logo">
        <van-image
          v-if="branding?.logoUrl"
          round
          width="80"
          height="80"
          fit="cover"
          :src="branding.logoUrl"
        />
        <van-icon v-else name="shop-o" size="40" color="#0065fd" />
      </div>
      <h1 class="login-page__title">
        {{ branding?.name || '企业食堂订餐' }}
      </h1>
      <p class="login-page__subtitle">
        {{ branding?.description || '员工在线点餐 · 订单查询 · 余额管理' }}
      </p>
    </div>

    <!-- 表单卡片 -->
    <div class="login-page__form-card">
      <!-- 手机号登录 -->
      <div class="login-page__tab-title">手机号登录</div>
      <van-form @submit="onPhoneSubmit">
        <van-cell-group inset>
          <van-field
            v-model="phoneForm.phone"
            name="phone"
            label="手机号"
            placeholder="请输入手机号"
            type="tel"
            maxlength="11"
            clearable
            :label-align="fieldAlign"
          />
          <van-field
            v-model="phoneForm.password"
            name="password"
            label="密码"
            placeholder="请输入密码(至少 8 位)"
            :type="showPhonePassword ? 'text' : 'password'"
            maxlength="20"
            :label-align="fieldAlign"
            :right-icon="showPhonePassword ? 'eye-o' : 'closed-eye'"
            @click-right-icon="showPhonePassword = !showPhonePassword"
          />
        </van-cell-group>

        <div class="login-page__submit">
          <van-button
            block
            round
            type="primary"
            native-type="submit"
            :loading="loading"
          >
            登录
          </van-button>
        </div>
      </van-form>

      <!-- 微信登录入口(仅微信浏览器内显示) -->
      <div v-if="isWechat" class="login-page__wechat">
        <van-divider>其他登录方式</van-divider>
        <van-button plain block icon="wechat" color="#07c160" @click="onWechatLogin">
          微信登录
        </van-button>
        <p class="login-page__wechat-hint">
          微信登录后,任意设备打开即自动登录;任一设备退出,各端同步退出。如需切换账号,请在微信内用手机号登录新账号,将自动完成账号绑定切换。
        </p>
      </div>
    </div>

    <!-- 底部版本号与版权 -->
    <div class="login-page__footer">
      <div class="login-page__version">v{{ version }}</div>
      <div class="login-page__copyright">© {{ new Date().getFullYear() }} 企业食堂订餐系统</div>
      <a
        v-if="siteConfig?.icpEnabled && siteConfig?.icpNumber"
        class="login-page__icp"
        href="https://beian.miit.gov.cn/"
        target="_blank"
        rel="noopener noreferrer"
      >
        {{ siteConfig.icpNumber }}
      </a>
    </div>

    <!-- 微信回调处理中遮罩 -->
    <van-overlay :show="wechatLoading" z-index="9999">
      <div class="login-page__wechat-loading">
        <van-loading size="36px" color="#ffffff">微信登录中...</van-loading>
      </div>
    </van-overlay>

    <!-- 微信绑定弹窗:首次微信登录需输入手机号+密码验证身份 -->
    <van-popup
      v-model:show="showBindPopup"
      position="bottom"
      round
      closeable
      :close-on-click-overlay="false"
      :style="{ maxHeight: '80%' }"
    >
      <div class="bind-popup">
        <div class="bind-popup__title">绑定员工账号</div>
        <p class="bind-popup__desc">
          首次使用微信登录,请输入手机号和密码验证身份并完成绑定。绑定后可直接微信一键登录。
        </p>
        <van-cell-group inset>
          <van-field
            v-model="bindForm.phone"
            label="手机号"
            placeholder="请输入手机号"
            type="tel"
            maxlength="11"
            clearable
            :label-align="fieldAlign"
          />
          <van-field
            v-model="bindForm.password"
            label="密码"
            placeholder="请输入密码(至少 8 位)"
            type="password"
            maxlength="20"
            :label-align="fieldAlign"
          />
        </van-cell-group>
        <div class="bind-popup__footer">
          <van-button
            block
            round
            type="primary"
            :loading="bindSubmitting"
            @click="onBindSubmit"
          >
            绑定并登录
          </van-button>
        </div>
      </div>
    </van-popup>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/variables' as *;

.login-page {
  min-height: 100vh;
  background: $brand-card;
  display: flex;
  flex-direction: column;

  // 顶部品牌区:浅色渐变背景
  &__header {
    text-align: center;
    padding: 48px 24px 40px;
    background: linear-gradient(180deg, #eaf2ff 0%, rgba(234, 242, 255, 0) 100%);
  }

  &__logo {
    width: 80px;
    height: 80px;
    margin: 0 auto 16px;
    background: $brand-card;
    border-radius: 20px;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    border: 1px solid $brand-border;
  }

  &__title {
    margin: 0;
    font-size: 22px;
    font-weight: 600;
    color: $text-primary;
  }

  &__subtitle {
    margin: 8px 0 0;
    font-size: 13px;
    color: $text-secondary;
  }

  // 表单卡片(对齐模板:border 替代 box-shadow,圆角 16px)
  &__form-card {
    margin: 0 16px;
    background: $brand-card;
    border-radius: 16px;
    border: 1px solid $brand-border;
    overflow: hidden;
  }

  &__tab-title {
    padding: 16px 16px 0;
    font-size: 15px;
    font-weight: 600;
    color: $text-primary;
  }

  &__submit {
    margin: 16px 16px 8px;
  }

  &__wechat {
    padding: 0 16px 16px;

    :deep(.van-divider) {
      margin: 8px 0 16px;
      color: $text-secondary;
      border-color: $border-color;
    }

    &-hint {
      margin: 12px 0 0;
      font-size: 12px;
      line-height: 1.6;
      color: $text-placeholder;
      text-align: center;
    }
  }

  &__footer {
    margin-top: auto;
    padding: 24px 0 calc(env(safe-area-inset-bottom) + 16px);
    text-align: center;
  }

  &__version {
    font-size: 12px;
    color: $text-placeholder;
  }

  &__copyright {
    margin-top: 4px;
    font-size: 11px;
    color: $text-placeholder;
  }

  &__icp {
    display: block;
    margin-top: 4px;
    font-size: 11px;
    color: $text-placeholder;
    text-decoration: none;
  }

  &__wechat-loading {
    display: flex;
    align-items: center;
    justify-content: center;
    height: 100%;
  }
}

/* 微信绑定弹窗 */
.bind-popup {
  padding: 20px 0 calc(env(safe-area-inset-bottom) + 16px);

  &__title {
    padding: 0 16px;
    font-size: 17px;
    font-weight: 600;
    color: $text-primary;
  }

  &__desc {
    padding: 8px 16px 16px;
    font-size: 13px;
    line-height: 1.5;
    color: $text-secondary;
  }

  &__footer {
    margin: 16px 16px 0;
  }
}
</style>
