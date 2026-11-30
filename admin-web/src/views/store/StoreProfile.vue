<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElButton, ElForm, ElFormItem, ElInput, ElMessage, ElMessageBox } from 'element-plus'
import { Copy, Eye, EyeOff, Image as ImageIcon, KeyRound, Save, Store as StoreIcon } from 'lucide-vue-next'
import Layout from '@/components/Layout.vue'
import PageContainer from '@/components/PageContainer.vue'
import ImageUploader from '@/components/ImageUploader.vue'
import { storeApi } from '@/api'
import type { Store } from '@/api/types'

/**
 * 门店信息(门店账号自助维护)。
 * 可修改:名称/地址/电话/简介/品牌图片;食堂编码只读,安全码仅可查看/复制/重置。
 */
const loading = ref(false)
const saving = ref(false)
const store = ref<Store | null>(null)

const form = reactive({
  name: '',
  address: '',
  phone: '',
  description: '',
  logoUrl: '',
  imageUrl: '',
  terminalBackgroundUrl: '',
})

const showCode = ref(false)
const resetting = ref(false)

function syncForm(s: Store | null): void {
  store.value = s
  form.name = s?.name || ''
  form.address = s?.address || ''
  form.phone = s?.phone || ''
  form.description = s?.description || ''
  form.logoUrl = s?.logoUrl || ''
  form.imageUrl = s?.imageUrl || ''
  form.terminalBackgroundUrl = s?.terminalBackgroundUrl || ''
}

async function load(): Promise<void> {
  loading.value = true
  try {
    syncForm(await storeApi.getCurrent())
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
}

async function save(): Promise<void> {
  if (!form.name.trim()) {
    ElMessage.warning('请填写食堂名称')
    return
  }
  saving.value = true
  try {
    const updated = await storeApi.updateCurrent({
      name: form.name.trim(),
      address: form.address.trim(),
      phone: form.phone.trim(),
      description: form.description.trim(),
      logoUrl: form.logoUrl,
      imageUrl: form.imageUrl,
      terminalBackgroundUrl: form.terminalBackgroundUrl,
    })
    syncForm(updated)
    ElMessage.success('门店信息已保存')
  } catch {
    /* 拦截器已提示 */
  } finally {
    saving.value = false
  }
}

async function resetSecurityCode(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '重置后，使用旧安全码绑定的取餐终端将立即失效，需要重新绑定。确认重置？',
      '重置安全码',
      { type: 'warning', confirmButtonText: '确认重置', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  resetting.value = true
  try {
    const res = await storeApi.resetCurrentSecurityCode()
    if (store.value) store.value = { ...store.value, securityCode: res.securityCode }
    showCode.value = true
    ElMessage.success('安全码已重置，请及时更新终端绑定')
  } catch {
    /* 拦截器已提示 */
  } finally {
    resetting.value = false
  }
}

async function copySecurityCode(): Promise<void> {
  const code = store.value?.securityCode
  if (!code) return
  try {
    await navigator.clipboard.writeText(code)
    ElMessage.success('已复制到剪贴板')
  } catch {
    ElMessage.warning('复制失败，请手动选择复制')
  }
}

onMounted(load)
</script>

<template>
  <Layout>
    <PageContainer title="门店信息" description="维护本食堂的基本资料、品牌图片与终端安全码。">
      <div v-loading="loading" class="max-w-3xl space-y-4">
        <div
          v-if="!loading && !store"
          class="rounded-xl border border-border bg-card p-6 text-sm text-text-muted"
        >
          当前账号未关联食堂，请联系超级管理员。
        </div>

        <template v-else>
          <!-- 基本资料 -->
          <div class="rounded-xl border border-border bg-card p-5 shadow-sm">
            <div class="mb-4 flex items-center gap-2">
              <StoreIcon class="h-4 w-4 text-primary" />
              <h3 class="text-sm font-medium text-text">基本资料</h3>
            </div>
            <ElForm :model="form" label-width="100px" label-position="right" class="max-w-2xl">
              <ElFormItem label="食堂名称" required>
                <ElInput v-model="form.name" placeholder="请输入食堂名称" maxlength="50" show-word-limit />
              </ElFormItem>
              <ElFormItem label="食堂编码">
                <ElInput :model-value="store?.code || ''" disabled placeholder="—" />
                <div class="mt-1 text-xs text-text-muted">食堂编码由系统分配，不可修改。</div>
              </ElFormItem>
              <ElFormItem label="地址">
                <ElInput v-model="form.address" placeholder="请输入食堂地址" maxlength="120" />
              </ElFormItem>
              <ElFormItem label="联系电话">
                <ElInput v-model="form.phone" placeholder="请输入联系电话" maxlength="20" />
              </ElFormItem>
              <ElFormItem label="食堂简介">
                <ElInput
                  v-model="form.description"
                  type="textarea"
                  :rows="2"
                  placeholder="一句话介绍食堂，显示在各端"
                  maxlength="200"
                  show-word-limit
                />
              </ElFormItem>
            </ElForm>
          </div>

          <!-- 品牌信息 -->
          <div class="rounded-xl border border-border bg-card p-5 shadow-sm">
            <div class="mb-4 flex items-center gap-2">
              <ImageIcon class="h-4 w-4 text-primary" />
              <h3 class="text-sm font-medium text-text">品牌信息</h3>
            </div>
            <div class="space-y-5">
              <div>
                <label class="mb-1.5 block text-sm font-medium text-text">企业 Logo</label>
                <ImageUploader
                  v-model="form.logoUrl"
                  label="Logo"
                  hint="显示在 H5 顶部、取餐终端顶栏、admin-web 侧栏(建议 1:1 正方形，请上传 PNG 格式以保留透明背景)"
                  :preview-size="80"
                  loose
                />
              </div>
              <div>
                <label class="mb-1.5 block text-sm font-medium text-text">食堂图片</label>
                <ImageUploader
                  v-model="form.imageUrl"
                  label="食堂图片"
                  hint="显示在食堂列表卡片、H5 登录页选择(建议 16:9 横图)"
                  :preview-size="120"
                  loose
                />
              </div>
              <div>
                <label class="mb-1.5 block text-sm font-medium text-text">取餐终端背景图</label>
                <ImageUploader
                  v-model="form.terminalBackgroundUrl"
                  label="终端背景"
                  hint="取餐终端待机页的主图/背景(建议 16:9 横图，留白以显示按钮)"
                  :preview-size="120"
                  loose
                />
              </div>
            </div>
          </div>

          <!-- 食堂安全码 -->
          <div class="rounded-xl border border-border bg-card p-5 shadow-sm">
            <div class="mb-4 flex items-center gap-2">
              <KeyRound class="h-4 w-4 text-primary" />
              <h3 class="text-sm font-medium text-text">食堂安全码</h3>
            </div>
            <p class="mb-3 text-xs text-text-muted">
              取餐终端绑定需要「管理员账号 + 密码 + 安全码」，请妥善保管，不要泄露给无关人员。
            </p>
            <div class="flex flex-wrap items-center gap-3 rounded-lg border border-border-light bg-bg-secondary px-4 py-3">
              <code class="flex-1 font-mono text-lg font-bold tracking-widest text-text">
                {{ showCode && store?.securityCode ? store.securityCode : '••••••••' }}
              </code>
              <ElButton link :icon="showCode ? EyeOff : Eye" @click="showCode = !showCode">
                {{ showCode ? '隐藏' : '显示' }}
              </ElButton>
              <ElButton link :icon="Copy" :disabled="!store?.securityCode" @click="copySecurityCode">
                复制
              </ElButton>
              <ElButton link type="warning" :icon="KeyRound" :loading="resetting" @click="resetSecurityCode">
                重置
              </ElButton>
            </div>
            <div class="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-700">
              重置安全码后，使用旧安全码绑定的终端将立即失效，需要重新绑定。
            </div>
          </div>

          <div class="flex justify-end">
            <ElButton type="primary" :icon="Save" :loading="saving" @click="save">保存修改</ElButton>
          </div>
        </template>
      </div>
    </PageContainer>
  </Layout>
</template>
