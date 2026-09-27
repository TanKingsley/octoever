<template>
  <div class="tab-content">
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>权限管理</h2><p>管理用户角色与访问权限</p></div><button class="tool-btn tool-btn-primary" @click="openUserEdit(null)">添加用户</button></div>
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
      <div class="stat-card" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);border-left:4px solid #94a3b8;"><div class="stat-val">{{permUsers.length}}</div><div class="stat-lbl">总用户数</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5);border-left:4px solid #fca5a5;"><div class="stat-val" style="color:#dc2626;">{{permUsers.filter(u=>u.role==='admin').length}}</div><div class="stat-lbl">管理员</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#eff6ff,#dbeafe);border-left:4px solid #3b82f6;"><div class="stat-val" style="color:#2563eb;">{{permUsers.filter(u=>u.role==='analyst').length}}</div><div class="stat-lbl">分析师</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#10b981;">{{permUsers.filter(u=>u.role==='viewer'||u.role==='editor').length}}</div><div class="stat-lbl">其他角色</div></div>
    </div>
    <div class="card fill" style="overflow:hidden;">
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>用户名</th><th>昵称</th><th>角色</th><th>邮箱</th><th>最近登录</th><th>状态</th><th style="width:100px;">操作</th></tr></thead><tbody>
        <tr v-for="u in permUsers" :key="u.username" style="height:34px;"><td style="font-weight:500;font-size:12px;">{{u.username}}</td><td style="font-size:12px;">{{u.nickname||'—'}}</td><td><span style="font-size:11px;padding:2px 8px;border-radius:10px;" :style="{background:u.role==='admin'?'#fef2f2':u.role==='analyst'?'#eff6ff':u.role==='editor'?'#f5fdf9':'#f8fafc',color:u.role==='admin'?'#dc2626':u.role==='analyst'?'#2563eb':u.role==='editor'?'#059669':'#64748b'}">{{u.role||'viewer'}}</span></td><td style="font-size:11px;color:var(--c-text-muted);">{{u.email||'—'}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{(u.last_login_at||'').slice(0,16)||'—'}}</td><td><span :style="{color:u.locked_until?'#ef4444':'#10b981'}">{{u.locked_until?'🔒 锁定':'● 正常'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openUserEdit(u)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" :class="armed==='user:'+u.username?'arm-on':'hover-red'" @click="delUser(u)" :title="armed==='user:'+u.username?'再点一次确认删除':'删除'"><span v-if="armed==='user:'+u.username" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button></div></td></tr>
      </tbody></table></div>
      <div v-if="permUsers.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无用户</div>
    </div>

    <div v-if="userEdit" class="modal-overlay" @click.self="userEdit=null"><div class="modal-box" style="max-width:440px"><div class="modal-header"><h3>{{userEdit._isNew?'新建':'编辑'}}用户</h3><button class="btn btn-ghost btn-sm" @click="userEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body"><div class="form-group"><label class="form-label">用户名</label><input v-model="userEdit.username" class="form-input" :disabled="!userEdit._isNew"></div><div class="form-group" v-if="userEdit._isNew"><label class="form-label">密码</label><input v-model="userEdit.password" type="password" class="form-input"></div><div class="form-group"><label class="form-label">角色</label><select v-model="userEdit.role" class="form-select"><option value="admin">admin</option><option value="analyst">analyst</option><option value="editor">editor</option><option value="viewer">viewer</option></select></div><div class="form-group"><label class="form-label">昵称</label><input v-model="userEdit.nickname" class="form-input"></div><div class="form-group"><label class="form-label">邮箱</label><input v-model="userEdit.email" class="form-input"></div><div class="modal-footer" style="display:flex;justify-content:flex-end;gap:8px;"><button class="btn btn-sm" @click="userEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveUser">{{userEdit._isNew?'创建':'保存'}}</button></div></div></div></div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useArmConfirm } from '../lib/arm.js'

const app = useAppStore()
const { armed, press } = useArmConfirm()
const permUsers = ref([])
const userEdit = ref(null)

async function loadPerm() { try { permUsers.value = await (await app.api('/api/v1/admin/users')).json() } catch (e) {} }
function openUserEdit(u) { userEdit.value = u ? { ...u, _isNew: false, password: '' } : { _isNew: true, username: '', password: '', role: 'analyst', nickname: '', email: '' } }
/* 写操作：失败弹 error，且**不关弹窗 / 不刷新**（关掉 = 丢掉刚填的表单，而失败正是还想再试的时候） */
async function saveUser() { const u = userEdit.value; try { await app.api(u._isNew ? '/api/v1/admin/users' : `/api/v1/admin/users/${u.username}`, { method: u._isNew ? 'POST' : 'PUT', body: u }); userEdit.value = null; loadPerm() } catch (e) { app.t(e.message || '保存用户失败', 'error') } }
/* 两击武装：首击只点亮（红实底 + 「确认删除」），二击才真删；4s 无第二击自动撤防。
   原来这里弹的是**原生 confirm** —— 与本页其它删除按钮的长相、语义都不一致。 */
async function delUser(u) { if (!press('user:' + u.username)) return; try { await app.api(`/api/v1/admin/users/${u.username}`, { method: 'DELETE' }); loadPerm() } catch (e) { app.t(e.message || '删除用户失败', 'error') } }

defineExpose({ loadPerm })
</script>

<style scoped>
.tab-content{display:flex;flex-direction:column;flex:1;min-height:0;gap:12px}
h2{font-size:20px;font-weight:700;margin:0}
h2+p{font-size:12px;color:var(--c-text-muted);margin:4px 0 0}
</style>
