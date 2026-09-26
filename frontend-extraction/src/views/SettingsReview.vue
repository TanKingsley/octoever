<template>
  <div class="tab-content">
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>审核管理</h2><p>配置审核规则、分配审核人、追踪审核质量</p></div><button class="tool-btn tool-btn-primary" @click="openReviewRuleEdit(null)">新增规则</button></div>
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:16px;">
      <div class="stat-card" style="background:linear-gradient(135deg,#fefafa,#fef0f0,#fdd5d5);box-shadow:0 8px 24px -4px rgba(239,68,68,.2);border-left:4px solid #fca5a5;"><div class="stat-val" style="color:#dc2626;">{{reviewStats.pending||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#ef4444;margin-right:6px;"></span>待审核</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);box-shadow:0 8px 24px -4px rgba(16,185,129,.25);border-left:4px solid #6ee7b7;"><div class="stat-val" style="color:#10b981;">{{reviewStats.today_reviewed||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#10b981;margin-right:6px;"></span>今日已审核</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#f5fdfd,#e6f9fa,#d0f2f5);box-shadow:0 8px 24px -4px rgba(6,182,212,.2);border-left:4px solid #67e8f9;"><div class="stat-val" style="color:#0891b2;">{{reviewStats.pass_rate||0}}%</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#06b6d4;margin-right:6px;"></span>审核通过率</div></div>
      <div class="stat-card" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);box-shadow:0 8px 24px -4px rgba(139,92,246,.2);border-left:4px solid #a78bfa;"><div class="stat-val" style="color:#7c3aed;">{{reviewStats.avg_duration>0?(reviewStats.avg_duration/60).toFixed(1)+' min':'—'}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#8b5cf6;margin-right:6px;"></span>平均审核耗时</div></div>
    </div>
    <div style="display:flex;border-bottom:2px solid var(--c-border-light);margin-bottom:12px;">
      <div v-for="rt in [{k:'rules',l:'审核规则'},{k:'auditors',l:'审核员'},{k:'stats',l:'审核统计'},{k:'logs',l:'操作日志'}]" :key="rt.k" @click="reviewSubTab=rt.k;if(rt.k==='stats')_delay(renderReviewTrend,100);if(rt.k==='logs')loadReviewLogs()" style="padding:8px 16px;cursor:pointer;font-size:13px;font-weight:500;" :style="{color:reviewSubTab===rt.k?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:reviewSubTab===rt.k?'2px solid var(--c-accent)':'2px solid transparent'}">{{rt.l}}</div>
    </div>
    <!-- 审核规则 -->
    <div v-if="reviewSubTab==='rules'" class="card fill" style="overflow:hidden;">
      <div class="btn-group" style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);"><select v-model="rvFilter" @change="rvPage=1" style="margin-left:auto;padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:120px;"><option value="">全部类型</option><option v-for="c in allConfigs" :value="c.id">{{c.name}}</option></select><select v-model="rvStatusFilter" @change="rvPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:100px;"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option></select><input v-model="rvSearch" @input="rvPage=1" placeholder="搜索规则..." style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:160px;"></div>
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>规则名称</th><th>适用配置</th><th>触发条件</th><th>审核人</th><th>状态</th><th style="width:130px;">操作</th></tr></thead><tbody>
        <tr v-for="r in pagedReviewRules" :key="r.id" style="height:34px;" :style="{opacity:r.enabled?'1':'.5'}"><td style="font-weight:500;font-size:12px;">{{r.name}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{rvConfigLabel(r)}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{r.trigger_mode==='all'?'全部结果':r.trigger_mode==='any'?'任一条件':'手动触发'}}</td><td style="font-size:11px;">{{r.primary_auditor||'—'}}<span v-if="r.backup_auditors&&r.backup_auditors.length"> 等{{r.backup_auditors.length+1}}人</span></td><td><span :style="{color:r.enabled?'#10b981':'#d1d5db'}">● {{r.enabled?'启用':'停用'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openReviewRuleEdit(r)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" @click="toggleReviewRule(r)" :class="r.enabled?'hover-orange':'hover-green'" :title="r.enabled?'停用':'启用'" v-html="r.enabled?app.icons.pause:app.icons.play"></button><button class="btn btn-xs btn-icon hover-red" v-if="!r.enabled" @click="deleteReviewRule(r)" title="删除" v-html="app.icons.trash"></button></div></td></tr>
      </tbody></table></div>
      <div v-if="reviewRules.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无审核规则</div>
    </div>
    <!-- 审核员 -->
    <div v-if="reviewSubTab==='auditors'" class="card fill" style="overflow:hidden;">
      <div style="padding:8px 12px;border-bottom:1px solid var(--c-border-light);display:flex;justify-content:flex-end;"><button class="tool-btn tool-btn-primary" @click="openAuditorEdit(null)">添加审核员</button></div>
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead><tr><th>审核员</th><th>负责配置</th><th>日上限</th><th>当前待审</th><th>今日已审</th><th>平均耗时</th><th>状态</th><th style="width:100px;">操作</th></tr></thead><tbody>
        <tr v-for="a in reviewAuditors" :key="a.username" style="height:34px;"><td style="font-weight:500;font-size:12px;">{{a.username}}</td><td style="font-size:11px;color:var(--c-text-muted);">{{(a.config_types||[]).join(', ')||'—'}}</td><td style="font-size:11px;">{{a.daily_limit||'—'}}</td><td style="font-size:11px;font-weight:500;" :style="{color:(a.current_pending||0)>=20?'#ef4444':(a.current_pending||0)>=10?'#f59e0b':''}">{{a.current_pending||0}}</td><td style="font-size:11px;">{{a.today_reviewed||0}}</td><td style="font-size:11px;">{{a.avg_duration_sec>0?(a.avg_duration_sec/60).toFixed(1)+'min':'—'}}</td><td><span :style="{color:a.status==='online'?'#10b981':a.status==='overload'?'#f59e0b':'#d1d5db'}">{{a.status==='online'?'● 在岗':a.status==='overload'?'⚠️ 过载':'○ 离岗'}}</span></td><td><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openAuditorEdit(a)" title="编辑" v-html="app.icons.edit"></button></div></td></tr>
      </tbody></table></div>
      <div v-if="reviewAuditors.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无审核员配置</div>
    </div>
    <!-- 审核统计 -->
    <div v-if="reviewSubTab==='stats'" class="review-stats-split" style="display:flex;flex:1;min-height:0;border:1px solid var(--c-border);border-radius:10px;background:var(--c-surface);overflow:hidden;">
      <div class="review-stats-left" style="flex:1;min-width:0;display:flex;flex-direction:column;min-height:0;">
        <div style="font-weight:600;font-size:12px;margin-bottom:8px;padding:12px 12px 0;flex-shrink:0;">按任务汇总</div>
        <div style="flex:1;min-height:0;overflow-y:auto;padding:0 12px 12px;"><table><thead style="position:sticky;top:0;z-index:2;background:var(--c-surface);"><tr><th>任务名称</th><th style="text-align:center;">总量</th><th style="text-align:center;">待审</th><th style="text-align:center;">已审</th><th style="text-align:center;">通过率</th></tr></thead><tbody>
          <tr v-for="t in reviewTaskSummary" :key="t.task_id" style="height:30px;font-size:11px;"><td>{{t.task_name||'—'}}</td><td style="text-align:center;">{{t.total}}</td><td style="text-align:center;color:#f59e0b;font-weight:500;">{{t.pending||0}}</td><td style="text-align:center;color:#10b981;">{{t.approved||0}}</td><td style="text-align:center;">{{t.total?Math.min(100,Math.round((t.approved||0)/t.total*100))+'%':'—'}}</td></tr>
        </tbody></table></div>
        <div v-if="!reviewTaskSummary.length" style="text-align:center;padding:20px;color:var(--c-text-muted);font-size:12px;">暂无审核记录</div>
      </div>
      <div class="review-stats-divider" style="width:5px;cursor:col-resize;background:var(--c-border-light);border-radius:2px;flex-shrink:0;transition:background .15s;" @mouseenter="$event.target.style.background='var(--c-accent)'" @mouseleave="$event.target.style.background='var(--c-border-light)'"></div>
      <div class="review-stats-right" style="flex:1.2;min-width:240px;padding:12px;display:flex;flex-direction:column;">
        <div style="font-weight:600;font-size:12px;margin-bottom:8px;">审核趋势 (近7天)</div>
        <div id="reviewTrendChart" style="flex:1;min-height:200px;"></div>
      </div>
    </div>
    <!-- 操作日志 -->
    <div v-if="reviewSubTab==='logs'" class="card fill" style="overflow:hidden;">
      <div style="display:flex;align-items:center;padding:8px 12px;border-bottom:1px solid var(--c-border-light);gap:8px;"><span style="font-size:11px;font-weight:500;color:var(--c-text-muted);">时间范围</span><select v-model="rvLogDays" @change="loadReviewLogs()" style="padding:3px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;"><option :value="1">今日</option><option :value="7">近7天</option><option :value="30" selected>近30天</option></select><span style="flex:1;"></span><span style="font-size:10px;color:var(--c-text-muted);">{{reviewLogs.length}} 条</span></div>
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead style="position:sticky;top:0;z-index:2;background:var(--c-surface);"><tr><th>时间</th><th>操作人</th><th>动作</th><th>任务名</th><th>文件名</th><th>详情</th></tr></thead><tbody>
        <tr v-for="l in reviewLogs" :key="l.id" style="height:28px;font-size:11px;"><td style="color:var(--c-text-muted);white-space:nowrap;">{{(l.created_at||'').slice(5,16)}}</td><td>{{l.username||'—'}}</td><td><span :style="{color:({create_rule:'#3b82f6',edit_rule:'#6366f1',delete_rule:'#ef4444',approve:'#10b981',reject:'#ef4444',correct:'#f59e0b',transfer:'#8b5cf6',timeout:'#94a3b8'})[l.action]||'#6b7280',fontWeight:500}">{{({create_rule:'创建规则',edit_rule:'编辑规则',delete_rule:'删除规则',approve:'通过',reject:'驳回',correct:'修正',transfer:'转派',timeout:'超时',undo:'撤回',add_auditor:'添加审核员',import:'导入'})[l.action]||l.action}}</span></td><td>{{rvLogTaskName(l)}}</td><td style="color:var(--c-text-muted);max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="rvLogFileName(l)">{{rvLogFileName(l)||'—'}}</td><td style="color:var(--c-text-muted);max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="l.detail">{{l.detail||'—'}}</td></tr>
      </tbody></table></div>
      <div v-if="reviewLogs.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);font-size:12px;">暂无操作日志</div>
    </div>

    <!-- Modals -->
    <div v-if="reviewEdit" class="modal-overlay" @click.self="reviewEdit=null"><div class="modal-box" style="max-width:600px;">
      <div class="modal-header"><h3>{{reviewEdit.id?'编辑':'新建'}}审核规则</h3><button class="btn btn-ghost btn-sm" @click="reviewEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
      <div class="modal-body" style="max-height:calc(90vh - 120px);overflow-y:auto;padding:20px 24px;">
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.info||''" style="width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-accent);flex-shrink:0;"></span>基础信息</div>
          <div style="padding:14px;">
            <div class="form-row"><div class="form-group"><label class="form-label">规则名称 <span style="color:var(--c-danger);">*</span></label><input v-model="reviewEdit.name" class="form-input" maxlength="64" placeholder="例：关键字段审核"></div><div class="form-group"><label class="form-label">状态</label><div style="display:flex;align-items:center;height:38px;"><label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="reviewEdit.enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:reviewEdit.enabled?'var(--c-accent)':'#d1d5db',position:'relative'}"><span style="position:absolute;top:2px;width:14px;height:14px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.15);transition:left .2s" :style="{left:reviewEdit.enabled?'16px':'2px'}"></span></span><span style="font-size:12px;">{{reviewEdit.enabled?'启用':'停用'}}</span></label></div></div></div>
            <div class="form-group" style="margin-top:4px;"><label class="form-label">适用配置</label><select v-model="reviewEdit.config_ids" class="form-select" multiple style="min-height:52px;"><option v-for="c in allConfigs" :key="c.id" :value="c.id">{{c.name}}</option></select><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">按住 Cmd/Ctrl 多选，不选则为全部配置生效</div></div>
          </div>
        </div>
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.magic||app.icons.robot||''" style="width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-accent);flex-shrink:0;"></span>审核条件</div>
          <div style="padding:14px;">
            <div v-if="(reviewEdit.conditions||[]).length">
              <div v-for="(c,i) in (reviewEdit.conditions||[])" :key="i" style="display:flex;align-items:center;gap:8px;padding:6px 10px;margin-bottom:6px;background:var(--c-surface-alt);border-radius:6px;border:1px solid var(--c-border-light);">
                <span style="font-size:10px;color:var(--c-text-muted);flex-shrink:0;">条件{{i+1}}</span>
                <select v-model="c.field" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;flex:1;"><option value="confidence">置信度</option><option value="empty_count">空值数量</option><option value="row_count">行数</option><option value="duration">耗时(ms)</option></select>
                <select v-model="c.operator" style="padding:3px 4px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:56px;"><option value=">">&gt;</option><option value=">=">&ge;</option><option value="<">&lt;</option><option value="<=">&le;</option><option value="=">=</option></select>
                <input v-model.number="c.value" type="number" style="width:70px;padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;" placeholder="值">
                <span @click="reviewEdit.conditions.splice(i,1)" v-html="app.icons.trash" style="width:14px;height:14px;display:inline-flex;cursor:pointer;color:var(--c-text-muted);flex-shrink:0;" title="删除"></span>
              </div>
            </div>
            <button class="btn btn-xs" @click="if(!reviewEdit.conditions)reviewEdit.conditions=[];reviewEdit.conditions.push({field:'confidence',operator:'<',value:80})" :disabled="(reviewEdit.conditions||[]).length>=5" style="width:100%;border:1px dashed var(--c-border);border-radius:6px;padding:6px;font-size:11px;color:var(--c-accent);">+ 添加条件 ({{(reviewEdit.conditions||[]).length}}/5)</button>
            <div v-if="!(reviewEdit.conditions||[]).length" style="font-size:11px;color:var(--c-text-muted);text-align:center;">不填则配合触发模式「全部结果」对所有提取结果生效</div>
          </div>
        </div>
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.user||''" style="width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-accent);flex-shrink:0;"></span>审核人与时限</div>
          <div style="padding:14px;">
            <div class="form-row"><div class="form-group"><label class="form-label">审核模式</label><select v-model="reviewEdit.audit_mode" class="form-select"><option value="single">单人审核</option><option value="joint">多人会审</option></select></div><div class="form-group"><label class="form-label">触发模式</label><select v-model="reviewEdit.trigger_mode" class="form-select"><option value="all">全部结果</option><option value="any">任一条件满足</option><option value="none">手动触发</option></select></div></div>
            <div class="form-row"><div class="form-group"><label class="form-label">主审核人</label><select v-model="reviewEdit.primary_auditor" class="form-select"><option value="">— 选择 —</option><option v-for="a in reviewAuditors" :key="a.username" :value="a.username">{{a.username}}</option></select></div><div class="form-group"><label class="form-label">备用审核人</label><select v-model="reviewEdit.backup_auditors" class="form-select" multiple style="min-height:52px;"><option v-for="a in reviewAuditors" :key="a.username" :value="a.username">{{a.username}}</option></select></div></div>
            <div class="form-row" style="margin-top:8px;"><div class="form-group"><label class="form-label">审核时限 (小时)</label><input v-model.number="reviewEdit.audit_timeout" class="form-input" type="number" min="1" max="168"></div><div class="form-group"><label class="form-label">超时处置</label><select v-model="reviewEdit.timeout_action" class="form-select"><option value="auto_pass">自动通过</option><option value="auto_reject">自动驳回</option><option value="escalate">升级处理</option></select></div></div>
            <div v-if="reviewEdit.audit_mode==='joint'" class="form-row" style="margin-top:8px;"><div class="form-group"><label class="form-label">会审时限 (小时)</label><input v-model.number="reviewEdit.joint_timeout" class="form-input" type="number" min="1" max="336"></div><div class="form-group"><label class="form-label">批量上限 (条)</label><input v-model.number="reviewEdit.batch_limit" class="form-input" type="number" min="1" max="500"></div></div>
            <div style="margin-top:10px;display:flex;align-items:center;gap:6px;"><label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="reviewEdit.allow_transfer" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:reviewEdit.allow_transfer?'var(--c-accent)':'#d1d5db',position:'relative'}"><span style="position:absolute;top:2px;width:14px;height:14px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.15);transition:left .2s" :style="{left:reviewEdit.allow_transfer?'16px':'2px'}"></span></span><span style="font-size:12px;">允许转派</span></label></div>
          </div>
        </div>
      </div>
      <div class="modal-footer"><button class="btn btn-sm" @click="reviewEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveReview">{{reviewEdit.id?'保存修改':'创建规则'}}</button></div>
    </div></div>

    <div v-if="auditorEdit" class="modal-overlay" @click.self="auditorEdit=null"><div class="modal-box" style="max-width:480px;"><div class="modal-header"><h3>{{auditorEdit._new?'添加':'编辑'}}审核员</h3><button class="btn btn-ghost btn-sm" @click="auditorEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body" style="padding:20px 24px;"><div class="form-row"><div class="form-group"><label class="form-label">用户名 <span style="color:var(--c-danger);" v-if="auditorEdit._new">*</span></label><input v-model="auditorEdit.username" class="form-input" :disabled="!auditorEdit._new" placeholder="审核员登录名"></div><div class="form-group"><label class="form-label">优先级</label><select v-model="auditorEdit.priority" class="form-select"><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select></div></div><div class="form-group"><label class="form-label">负责配置</label><select v-model="auditorEdit.config_types" class="form-select" multiple style="min-height:52px;"><option v-for="c in allConfigs" :key="c.id" :value="c.name">{{c.name}}</option></select><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">按住 Cmd/Ctrl 多选</div></div><div class="form-row"><div class="form-group"><label class="form-label">日审核上限</label><input v-model.number="auditorEdit.daily_limit" class="form-input" type="number" min="1" max="9999"></div><div class="form-group"><label class="form-label">工作状态</label><select v-model="auditorEdit.status" class="form-select"><option value="online">● 在岗</option><option value="offline">○ 离岗</option><option value="overload">⚠️ 过载</option></select></div></div></div><div class="modal-footer"><button class="btn btn-sm" @click="auditorEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveAuditor">{{auditorEdit._new?'添加':'保存'}}</button></div></div></div>
  </div>
</template>

<script setup>
import { ref, computed, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app.js'
// ⛔ 别改回静态 `import * as echarts from 'echarts'`（1MB 会进入口 chunk）。见 lib/echarts.js。
import { loadEcharts } from '../lib/echarts.js'

const app = useAppStore()
const reviewSubTab = ref('rules'); const reviewRules = ref([]); const reviewEdit = ref(null); const reviewAuditors = ref([]); const auditorEdit = ref(null)
const reviewStats = ref({ pending: 0, today_reviewed: 0, pass_rate: 0, avg_duration: 0 }); const reviewLogs = ref([]); const rvLogDays = ref(30)
const rvFilter = ref(''); const rvStatusFilter = ref(''); const rvSearch = ref(''); const rvPage = ref(1); const allConfigs = ref([])
const reviewRecords = ref([])
let _taskNameMap = {}
let _reviewTrendChart = null
// 🔴 实例必须在**卸载**时也 dispose：原先只有「自己重渲染前先 dispose 旧的」这一半，
//    切走 tab（`SettingsView` 是 `v-if` ⇒ 整个设置屏卸载）时实例连同它的 ResizeObserver
//    一起留在后台。同一件事的样板见 `SettingsSchedule.vue::_disposeSchedCharts` + 它那句 onUnmounted。
onUnmounted(() => { if (_reviewTrendChart) try { _reviewTrendChart.dispose() } catch (e) {} _reviewTrendChart = null })

function _delay(fn, ms) { setTimeout(fn, ms) }

const filteredReview = computed(() => { let l = reviewRules.value; if (rvFilter.value) l = l.filter(r => (r.config_ids || []).includes(rvFilter.value)); if (rvStatusFilter.value === 'enabled') l = l.filter(r => r.enabled); if (rvStatusFilter.value === 'disabled') l = l.filter(r => !r.enabled); if (rvSearch.value) l = l.filter(r => r.name.toLowerCase().includes(rvSearch.value.toLowerCase())); return l })
const pagedReviewRules = computed(() => { const s = (rvPage.value - 1) * 10; return filteredReview.value.slice(s, s + 10) })
const reviewTaskSummary = computed(() => { const map = {}; reviewRecords.value.forEach(r => { const tid = r.task_id || '__unknown__'; if (!map[tid]) map[tid] = { task_id: tid, task_name: _taskNameMap[tid] || tid, total: 0, pending: 0, approved: 0, rejected: 0 }; map[tid].total++; if (r.status === 'pending') map[tid].pending++; else if (r.status === 'approved' || r.status === 'corrected') map[tid].approved++; else if (r.status === 'rejected') map[tid].rejected++ }); return Object.values(map).sort((a, b) => b.total - a.total) })

async function loadReview() {
  try { const [p1, p2, p3, p4, p5, p6] = await Promise.all([app.api('/api/v1/review/rules'), app.api('/api/v1/review/auditors'), app.api('/api/v1/review/stats'), app.api('/api/v1/review/records?days=30&limit=9999'), app.api('/api/v1/extraction/tasks?days=30&limit=9999'), app.api('/api/v1/extraction/configs')]); const [j1, j2, j3, j4, j5, j6] = await Promise.all([p1.json(), p2.json(), p3.json(), p4.json(), p5.json(), p6.json()]); reviewRules.value = j1.rules || []; reviewAuditors.value = j2.auditors || []; reviewStats.value = j3; reviewRecords.value = j4.records || []; const tasks = j5.tasks || []; _taskNameMap = {}; tasks.forEach(t => { _taskNameMap[t.id] = t.name || '' }); allConfigs.value = j6 } catch (e) {}
  renderReviewTrend()
}
async function loadReviewLogs() { try { const r = await app.api('/api/v1/review/logs?days=' + rvLogDays.value + '&limit=500'); reviewLogs.value = ((await r.json()).logs || []) } catch (e) {} }
function rvLogTaskName(l) { const t = l.target || ''; const m = t.match(/^任务(.+)$/); if (m) { const tid = m[1]; return _taskNameMap[tid] || tid.slice(0, 12) } return t || '—' }
function rvLogFileName(l) { const t = l.target || ''; const m = t.match(/^任务(.+)$/); if (m) { const tid = m[1]; const rr = reviewRecords.value.find(r => r.task_id === tid); return (rr && rr.source_ref) || '' } return '' }
function rvConfigLabel(r) { const ids = r.config_ids || []; if (!ids.length) return '全部'; return ids.map(id => { const c = allConfigs.value.find(x => x.id === id); return c ? c.name : id.slice(0, 8) }).join(',') }
function openReviewRuleEdit(r) { reviewEdit.value = r ? { ...r, conditions: r.conditions || [] } : { id: '', name: '', enabled: true, config_ids: [], conditions: [], audit_mode: 'single', trigger_mode: 'any', primary_auditor: '', backup_auditors: [], audit_timeout: 24, timeout_action: 'auto_pass', joint_timeout: 48, batch_limit: 50, allow_transfer: true } }
/* 写操作：失败弹 error，**不关编辑弹窗**（失败时用户正想改一改再来一次）。
   开关类走乐观更新 ⇒ 回滚时必须说一句话（否则 UI 悄悄弹回去像「鼠标点歪了」）。 */
async function saveReview() { const r = reviewEdit.value; if (!r.name.trim()) return; try { await app.api(r.id ? `/api/v1/review/rules/${r.id}` : '/api/v1/review/rules', { method: r.id ? 'PUT' : 'POST', body: r }); reviewEdit.value = null; loadReview() } catch (e) { app.t(e.message || '保存规则失败', 'error') } }
async function toggleReviewRule(r) { r.enabled = !r.enabled; try { await app.api('/api/v1/review/rules/' + r.id, { method: 'PUT', body: { enabled: r.enabled } }) } catch (e) { r.enabled = !r.enabled; app.t(e.message || '启停规则失败', 'error') } }
async function deleteReviewRule(r) { try { await app.api('/api/v1/review/rules/' + r.id, { method: 'DELETE' }); loadReview() } catch (e) { app.t(e.message || '删除规则失败', 'error') } }
function openAuditorEdit(a) { auditorEdit.value = a ? { ...a, _new: false } : { _new: true, username: '', config_types: [], daily_limit: 200, priority: 'high', status: 'online' } }
async function saveAuditor() { const a = auditorEdit.value; if (!a.username.trim()) return; try { await app.api(a._new ? '/api/v1/review/auditors' : '/api/v1/review/auditors/' + a.username, { method: a._new ? 'POST' : 'PUT', body: a }); auditorEdit.value = null; loadReview() } catch (e) { app.t(e.message || '保存审核员失败', 'error') } }
async function delAuditor(uname) { try { await app.api('/api/v1/review/auditors/' + uname, { method: 'DELETE' }); loadReview() } catch (e) { app.t(e.message || '删除审核员失败', 'error') } }

function renderReviewTrend() {
  setTimeout(async () => {
    let echarts; try { echarts = await loadEcharts() } catch (e) { return }  // 图表是装饰性的，拉不到就静默不出图
    // ⚠️ 查 DOM 必须在 await **之后**：等待期间组件可能已卸载，元素随之消失。
    const el = document.getElementById('reviewTrendChart'); if (!el) return
    if (_reviewTrendChart) try { _reviewTrendChart.dispose() } catch (e) {}
    const days = []; const reviewed = []; const approved = []; const passRate = []; const now = new Date()
    for (let i = 6; i >= 0; i--) { const d = new Date(now); d.setDate(d.getDate() - i); const ds = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); days.push(ds.slice(5)); const prefix = ds; let rv = 0, ap = 0; reviewRecords.value.forEach(r => { if ((r.completed_at || r.created_at || '').startsWith(prefix)) { rv++; if (r.status === 'approved' || r.status === 'corrected') ap++ } }); reviewed.push(rv); approved.push(ap); passRate.push(Math.min(100, rv > 0 ? Math.round(ap / rv * 100) : 0)) }
    _reviewTrendChart = echarts.init(el); _reviewTrendChart.setOption({ tooltip: { trigger: 'axis' }, legend: { data: ['审核量', '通过量', '通过率'], top: 4, left: 'center', textStyle: { fontSize: 10 } }, grid: { top: 36, left: 40, right: 52, bottom: 20 }, xAxis: { type: 'category', data: days, axisLabel: { fontSize: 10 } }, yAxis: [{ type: 'value', axisLabel: { fontSize: 10 }, splitLine: { lineStyle: { color: '#f3f4f6' } } }, { type: 'value', min: 0, max: 100, axisLabel: { fontSize: 10, formatter: '{value}%' } }], series: [{ name: '审核量', type: 'bar', data: reviewed, itemStyle: { color: '#3b82f6' }, barMaxWidth: 16, barGap: '0%' }, { name: '通过量', type: 'bar', data: approved, itemStyle: { color: '#93c5fd' }, barMaxWidth: 16 }, { name: '通过率', type: 'line', yAxisIndex: 1, data: passRate, itemStyle: { color: '#f59e0b' }, lineStyle: { width: 2 }, symbol: 'circle', symbolSize: 6 }] })
  }, 300)
}

defineExpose({ loadReview })
</script>

<style scoped>
.tab-content{display:flex;flex-direction:column;flex:1;min-height:0;gap:12px}
h2{font-size:20px;font-weight:700;margin:0}
h2+p{font-size:12px;color:var(--c-text-muted);margin:4px 0 0}
</style>
