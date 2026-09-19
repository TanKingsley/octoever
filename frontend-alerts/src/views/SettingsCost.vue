<template>
  <div class="tab-content">
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;"><div><h2>成本管理</h2><p>管理模型计费规则、预算限额与成本统计</p></div><button class="tool-btn tool-btn-primary" @click="openCostEdit(null)"><span v-html="app.icons.edit" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>新增模型</button></div>
    <div class="cost-split" style="display:flex;gap:0;flex:1;min-height:0;">
    <div class="cost-split-left" style="flex:0 0 58%;min-width:420px;overflow:hidden;display:flex;flex-direction:column;padding-right:6px;">
    <div class="stat-grid" style="grid-template-columns:repeat(4,1fr);margin-bottom:12px;">
      <div class="stat-card" @click="costFilter='';costPage=1;selectedCostId='';costDetail=null" style="background:linear-gradient(135deg,#f8fafc,#eef2f6);border-left:4px solid #3b82f6;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="font-size:16px;">{{costTotal>0?'¥'+costTotal.toFixed(2):'—'}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#3b82f6;margin-right:6px;"></span>本期总成本</div></div>
      <div class="stat-card" @click="costFilter='';costPage=1;selectedCostId='';costDetail=null" style="background:linear-gradient(135deg,#f5fdf9,#e6f9f0,#d1f5e3);border-left:4px solid #6ee7b7;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#10b981;font-size:16px;">{{costBudgetPct>0?costBudgetPct.toFixed(1)+'%':'—'}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#10b981;margin-right:6px;"></span>预算使用率</div></div>
      <div class="stat-card" @click="costFilter=costFilter==='alert'?'':'alert';costPage=1;selectedCostId='';costDetail=null" style="background:linear-gradient(135deg,#fffcf5,#fef6e0,#fde9b0);border-left:4px solid #f59e0b;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#d97706;font-size:16px;">{{costAlertCount}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#f59e0b;margin-right:6px;"></span>预警模型数</div></div>
      <div class="stat-card" @click="costFilter='';costPage=1;selectedCostId='';costDetail=null" style="background:linear-gradient(135deg,#f5f3ff,#ede9fe,#ddd6fe);border-left:4px solid #8b5cf6;cursor:pointer;padding:10px 12px;"><div class="stat-val" style="color:#7c3aed;font-size:16px;">{{costStats.total_calls||0}}</div><div class="stat-lbl"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#8b5cf6;margin-right:6px;"></span>累计调用</div></div>
    </div>
    <div class="btn-group" style="margin-bottom:12px;">
      <select v-model="costProvFilter" @change="costPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:110px;"><option value="">全部提供商</option><option value="deepseek">深度求索</option><option value="anthropic">Anthropic</option><option value="openai">OpenAI</option><option value="internal">内部模型</option><option value="other">其他</option></select>
      <select v-model="costModeFilter" @change="costPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:130px;"><option value="">全部计费模式</option><option value="token">Token 计量</option><option value="token_media">Token+多媒体</option><option value="request">按请求计量</option><option value="duration">按推理时长</option><option value="periodic">周期定额</option></select>
      <select v-model="costFilter" @change="costPage=1" style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:100px;"><option value="">全部状态</option><option value="enabled">启用</option><option value="disabled">停用</option><option value="alert">预警</option></select>
      <input v-model="costSearch" @input="costPage=1" placeholder="搜索模型名称..." style="padding:5px 10px;font-size:11.5px;border:1px solid var(--c-border);border-radius:6px;width:180px;">
    </div>
    <div class="card fill" style="overflow:hidden;">
      <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table>
        <thead><tr><th style="width:30px;"></th><th>模型名称</th><th>提供商</th><th style="text-align:center;">计费模式</th><th>周期花费</th><th>预算使用率</th><th>状态</th><th style="width:130px;">操作</th></tr></thead><tbody>
          <tr v-for="m in pagedCostModels" :key="m.id" style="height:34px;cursor:pointer;" :class="{'cost-row-selected':selectedCostId===m.id}" :style="{opacity:m.enabled?'1':'.55'}" @click="selectedCostId=selectedCostId===m.id?'':m.id;costDetail=m;costDetailTab='basic';if(selectedCostId)loadCostRecords()">
            <td @click.stop><input type="checkbox" :value="m.id" v-model="costSelectedIds" style="width:13px;height:13px;"></td>
            <td style="font-weight:500;font-size:12px;">{{m.name}}<div style="font-size:10px;color:var(--c-text-muted);">{{m.id}}</div></td>
            <td style="font-size:12px;">{{costProvLabel(m.provider)}}</td>
            <td style="font-size:11px;color:var(--c-text-muted);text-align:center;">{{costPricingLabel(m.pricing_mode)}}</td>
            <td style="font-size:11px;">{{m.month_cost>0?'¥'+m.month_cost.toFixed(2):'—'}}</td>
            <td><div class="progress" style="height:6px;width:80px;display:inline-block;vertical-align:middle;margin-right:6px;"><div class="progress-bar" :class="(m.budget_usage_pct||0)>=80?'warning':(m.budget_usage_pct||0)>=100?'danger':'success'" :style="{width:Math.min(100,m.budget_usage_pct||0)+'%'}"></div></div><span style="font-size:10px;color:var(--c-text-muted);">{{(m.budget_usage_pct||0)>0?(m.budget_usage_pct||0).toFixed(1)+'%':'—'}}</span></td>
            <td><span :style="{color:m.enabled?'#10b981':'#d1d5db'}">● {{m.enabled?'启用':'停用'}}</span></td>
            <td @click.stop><div class="btn-group"><button class="btn btn-xs btn-icon hover-blue" @click="openCostEdit(m)" title="编辑" v-html="app.icons.edit"></button><button class="btn btn-xs btn-icon" @click="toggleCostModel(m)" :class="m.enabled?'hover-orange':'hover-green'" :title="m.enabled?'停用':'启用'" v-html="m.enabled?app.icons.pause:app.icons.play"></button></div></td>
          </tr>
        </tbody></table></div>
      <div v-if="costModels.length===0" style="text-align:center;padding:40px;color:var(--c-text-muted);">暂无模型配置</div>
    </div>
    <div v-if="costSelectedIds.length>0" style="position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:var(--c-surface);border-radius:14px;padding:12px 24px;box-shadow:0 8px 32px rgba(0,0,0,.12);z-index:50;display:flex;align-items:center;gap:16px;border:1px solid var(--c-border);"><span style="font-size:13px;font-weight:600;">已选 {{costSelectedIds.length}} 项</span><button class="btn btn-sm" @click="costSelectedIds=[]">取消选择</button></div>
    <div v-if="costTotalPages>1" class="pagination" style="margin-top:auto;display:flex;align-items:center;justify-content:center;gap:6px;padding:6px 0;"><button :disabled="costPage<=1" @click="costPage--" style="border-radius:6px;font-size:11px;padding:3px 10px;">◀</button><span style="font-size:11px;color:var(--c-text-muted);">{{costPage}}/{{costTotalPages}}</span><button :disabled="costPage>=costTotalPages" @click="costPage++" style="border-radius:6px;font-size:11px;padding:3px 10px;">▶</button></div>
    </div>
    <div class="cost-split-divider" style="width:3px;cursor:col-resize;background:var(--c-border-light);border-radius:2px;flex-shrink:0;"></div>
    <div class="cost-split-right" style="flex:1;min-width:340px;overflow:hidden;display:flex;flex-direction:column;padding-left:6px;">
    <cost-octopus v-if="!selectedCostId"></cost-octopus>
    <div v-if="selectedCostId&&costDetail" class="card fill" style="overflow:hidden;border-radius:10px;margin-bottom:0;">
      <div style="display:flex;align-items:center;padding:10px 14px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);gap:8px;"><span style="font-weight:600;font-size:13px;flex:1;">{{costDetail.name}} 详情</span><span @click="selectedCostId='';costDetail=null" style="cursor:pointer;font-size:12px;color:var(--c-text-muted);" title="关闭">✕</span></div>
      <div style="display:flex;border-bottom:1px solid var(--c-border-light);"><div v-for="ct in [{k:'basic',l:'基础信息'},{k:'records',l:'成本明细'}]" :key="ct.k" @click="costDetailTab=ct.k;if(ct.k==='records')loadCostRecords()" style="padding:7px 14px;cursor:pointer;font-size:12px;font-weight:600;" :style="{color:costDetailTab===ct.k?'var(--c-accent)':'var(--c-text-secondary)',borderBottom:costDetailTab===ct.k?'2px solid var(--c-accent)':'2px solid transparent'}">{{ct.l}}</div></div>
      <div style="padding:12px 14px;flex:1;min-height:0;display:flex;flex-direction:column;">
        <div v-if="costDetailTab==='basic'" style="overflow-y:auto;flex:1;min-height:0;">
          <div class="cost-info-card">
            <div class="cost-info-card-title"><span v-html="app.icons.info||''" style="display:inline-flex;color:var(--c-text);margin-right:3px;"></span>基础信息</div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 16px;">
              <div><span style="font-size:10px;color:var(--c-text-muted);">模型标识</span><div style="font-size:13px;font-weight:600;">{{costDetail.identifier}}</div></div>
              <div><span style="font-size:10px;color:var(--c-text-muted);">提供商</span><div style="font-size:13px;">{{costProvLabel(costDetail.provider)}}</div></div>
              <div><span style="font-size:10px;color:var(--c-text-muted);">计费模式</span><div style="font-size:13px;">{{costPricingLabel(costDetail.pricing_mode)}}</div></div>
              <div><span style="font-size:10px;color:var(--c-text-muted);">结算币种</span><div style="font-size:13px;">{{costDetail.currency||'CNY'}}</div></div>
              <div><span style="font-size:10px;color:var(--c-text-muted);">上下文限制</span><div style="font-size:13px;">{{costDetail.context_limit||4096}} tokens</div></div>
              <div><span style="font-size:10px;color:var(--c-text-muted);">最大输出</span><div style="font-size:13px;">{{costDetail.max_output_tokens||8192}} tokens</div></div>
              <div><span style="font-size:10px;color:var(--c-text-muted);">超时 / 重试</span><div style="font-size:13px;">{{costDetail.timeout||60}}s / {{costDetail.max_retries||3}}次</div></div>
              <div><span style="font-size:10px;color:var(--c-text-muted);">状态</span><div style="font-size:13px;"><span :style="{color:costDetail.enabled?'#10b981':'#d1d5db'}">● {{costDetail.enabled?'启用':(costDetail.blocked_reason?'⏸️ 预算暂停':'停用')}}</span></div></div>
            </div>
          </div>
          <div class="cost-info-card">
            <div class="cost-info-card-title"><span v-html="app.icons.zap" style="display:inline-flex;color:var(--c-text);margin-right:3px;"></span>价格档位</div>
            <div v-if="costDetail.pricing_mode==='token'||costDetail.pricing_mode==='token_media'" style="font-size:12px;line-height:2.2;">
              <div style="display:flex;justify-content:space-between;"><span>输入单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.input_price||0).toFixed(2)}}</b></div>
              <div style="display:flex;justify-content:space-between;"><span>输出单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.output_price||0).toFixed(2)}}</b></div>
              <div style="font-size:10px;color:var(--c-text-muted);text-align:right;">单位：{{costDetail.price_unit||'1M'}} tokens</div>
            </div>
            <div v-if="costDetail.pricing_mode=='token_media'" style="font-size:12px;line-height:2.2;border-top:1px dashed var(--c-border-light);margin-top:6px;padding-top:6px;"><div style="display:flex;justify-content:space-between;"><span>图片单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.image_price||0).toFixed(4)}}</b></div><div style="font-size:10px;color:var(--c-text-muted);text-align:right;">单位：张</div></div>
            <div v-if="costDetail.pricing_mode=='request'" style="font-size:13px;"><div style="display:flex;justify-content:space-between;"><span>请求单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.request_price||0).toFixed(4)}}</b></div></div>
            <div v-if="costDetail.pricing_mode=='duration'" style="font-size:13px;"><div style="display:flex;justify-content:space-between;"><span>推理单价</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.duration_price||0).toFixed(6)}}</b></div><div style="font-size:10px;color:var(--c-text-muted);text-align:right;">单位：秒</div></div>
            <div v-if="costDetail.pricing_mode=='periodic'" style="font-size:13px;"><div style="display:flex;justify-content:space-between;"><span>固定成本</span><b>{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.periodic_cost||0).toFixed(2)}}</b></div><div style="font-size:10px;color:var(--c-text-muted);text-align:right;">单位：月</div></div>
          </div>
          <div class="cost-info-card">
            <div class="cost-info-card-title"><span v-html="app.icons.chart" style="display:inline-flex;color:var(--c-text);margin-right:3px;"></span>预算预警</div>
            <div style="display:flex;gap:10px;margin-bottom:8px;">
              <div style="flex:1;text-align:center;"><div style="font-size:10px;color:var(--c-text-muted);">{{(costDetail.budget_period||'monthly')==='daily'?'日预算':(costDetail.budget_period||'monthly')==='weekly'?'周预算':'月预算'}}</div><div style="font-size:18px;font-weight:700;">{{costDetail.currency==='USD'?'$':'¥'}}{{((costDetail.budget_limit||costDetail.monthly_budget||0)).toFixed(2)}}</div></div>
              <div style="flex:1;text-align:center;"><div style="font-size:10px;color:var(--c-text-muted);">已消耗</div><div style="font-size:18px;font-weight:700;" :style="{color:(costDetail.budget_usage_pct||0)>=80?'#f59e0b':''}">{{costDetail.currency==='USD'?'$':'¥'}}{{(costDetail.month_cost||0).toFixed(2)}}</div></div>
              <div style="flex:1;text-align:center;"><div style="font-size:10px;color:var(--c-text-muted);">使用率</div><div style="font-size:18px;font-weight:700;" :style="{color:(costDetail.budget_usage_pct||0)>=80?'#f59e0b':'#10b981'}">{{(costDetail.budget_usage_pct||0).toFixed(1)}}%</div></div>
            </div>
            <div class="progress" style="margin:6px 0;"><div class="progress-bar" :class="(costDetail.budget_usage_pct||0)>=80?'warning':(costDetail.budget_usage_pct||0)>=100?'danger':'success'" :style="{width:Math.min(100,costDetail.budget_usage_pct||0)+'%'}"></div></div>
            <div v-if="(costDetail.budget_usage_pct||0)>=80" style="margin-top:4px;padding:5px 10px;background:#fffbeb;border-radius:6px;font-size:11px;color:#92400e;">⚠️ 已超 {{(costDetail.budget_usage_pct||0)>=100?'100':'80'}}% 预警线</div>
            <div style="margin-top:10px;display:flex;gap:12px;font-size:10.5px;color:var(--c-text-muted);">
              <div style="flex:1;" v-if="costDetail.warn_enabled"><span style="color:#f59e0b;">⚠️ 预警</span> {{costDetail.warn_type==='percent'?costDetail.warn_value+'%':'¥'+costDetail.warn_value}}<span v-if="(costDetail.warn_channels||[]).length"> → {{costDetail.warn_channels.join(',')}}</span></div>
              <div style="flex:1;" v-if="costDetail.limit_enabled"><span style="color:#ef4444;">🛑 限额</span> {{costDetail.limit_type==='percent'?costDetail.limit_value+'%':'¥'+costDetail.limit_value}} · {{({alert:'仅告警',throttle:'访问限流',block:'暂停调用',fallback:'自动降级'})[costDetail.limit_action]||costDetail.limit_action}}<span v-if="(costDetail.limit_channels||[]).length"> → {{costDetail.limit_channels.join(',')}}</span></div>
            </div>
          </div>
        </div>
        <div v-if="costDetailTab==='records'" style="display:flex;flex-direction:column;flex:1;min-height:0;">
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px;flex-shrink:0;"><span style="font-size:11px;font-weight:500;color:var(--c-text-muted);">时间范围</span><select v-model="costRecordDays" @change="loadCostRecords()" style="padding:3px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;"><option :value="1">今日</option><option :value="7" selected>近7天</option><option :value="30">本月</option></select><span style="flex:1;"></span><span style="font-size:10px;color:var(--c-text-muted);">{{costRecords.length}} 条记录</span></div>
          <!-- 图表区 -->
          <div v-if="costRecords.length>0" style="display:flex;flex-direction:column;gap:8px;margin-bottom:8px;flex-shrink:0;">
            <div style="position:relative;background:var(--c-surface-alt);border-radius:8px;border:1px solid var(--c-border-light);height:180px;"><span style="position:absolute;top:8px;left:12px;font-size:11px;font-weight:600;color:var(--c-text-muted);z-index:5;pointer-events:none;">每日成本趋势 · ¥{{costRecordsTotalCost}}</span><div id="costTrendChart" style="width:100%;height:100%;"></div></div>
            <div style="display:flex;gap:8px;">
              <div style="position:relative;flex:1;background:var(--c-surface-alt);border-radius:8px;border:1px solid var(--c-border-light);height:180px;"><span style="position:absolute;top:8px;left:12px;font-size:11px;font-weight:600;color:var(--c-text-muted);z-index:5;pointer-events:none;">API 调用次数 · {{costRecordsTotalCalls}} 次</span><div id="costCallChart" style="width:100%;height:100%;"></div></div>
              <div style="position:relative;flex:1;background:var(--c-surface-alt);border-radius:8px;border:1px solid var(--c-border-light);height:180px;"><span style="position:absolute;top:8px;left:12px;font-size:11px;font-weight:600;color:var(--c-text-muted);z-index:5;pointer-events:none;">Token 消耗量 · {{costRecordsTotalTokens}}</span><div id="costTokenChart" style="width:100%;height:100%;"></div></div>
            </div>
          </div>
          <div class="table-wrap" style="flex:1;min-height:0;overflow-y:auto;"><table><thead style="position:sticky;top:0;z-index:2;background:var(--c-surface);"><tr><th>用户</th><th>场景</th><th>输入</th><th>输出</th><th>耗时</th><th>成本</th><th>状态</th><th>时间</th></tr></thead><tbody>
            <tr v-for="cr in costRecords" :key="cr.id" style="height:26px;font-size:10.5px;"><td>{{cr.username||'—'}}</td><td>{{cr.task_name?cr.task_name.slice(0,12):'—'}}</td><td>{{cr.input_tokens||0}}</td><td>{{cr.output_tokens||0}}</td><td style="color:var(--c-text-muted);">{{cr.duration_ms?cr.duration_ms+'ms':'—'}}</td><td>¥{{(cr.cost||0).toFixed(6)}}</td><td :style="{color:cr.status==='success'?'#10b981':'#ef4444'}">{{cr.status||'—'}}</td><td style="color:var(--c-text-muted);">{{(cr.created_at||'').slice(5,16)}}</td></tr>
          </tbody></table></div>
          <div v-if="costRecords.length===0" style="text-align:center;padding:20px;color:var(--c-text-muted);font-size:12px;">暂无调用记录</div>
        </div>
      </div>
    </div>
    </div>
    </div>

    <!-- 成本模型编辑 Modal -->
    <div v-if="costEdit" class="modal-overlay" @click.self="costEdit=null"><div class="modal-box" style="max-width:640px;">
      <div class="modal-header"><h3>{{costEdit.id?'编辑':'新增'}}模型配置</h3><button class="btn btn-ghost btn-sm" @click="costEdit=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
      <div class="modal-body" style="max-height:calc(90vh - 120px);overflow-y:auto;padding:20px 24px;">
        <!-- 选择模型 (仅新建) -->
        <div v-if="!costEdit.id" class="form-group" style="margin-bottom:16px;">
          <label class="form-label">选择模型 <span style="color:var(--c-danger);">*</span></label>
          <select class="form-select" v-model="costPickedModel" @change="onPickCostModel" style="width:100%;">
            <option value="">-- 从模型管理中选择已测试成功的模型 --</option>
            <option v-for="am in availableModels" :key="am.identifier" :value="am.identifier" :disabled="am.has_pricing">{{am.name}} ({{am.model_name}}){{am.has_pricing?' — 已定价':''}}</option>
          </select>
        </div>
        <div v-if="costEdit.id&&costEdit.name" style="margin-bottom:16px;font-size:12px;color:var(--c-accent);">🔗 已关联模型：{{costEdit.name}}（{{costEdit.identifier}}）</div>
        <!-- 基础信息 -->
        <div class="form-row"><div class="form-group"><label class="form-label">模型名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="costEdit.name" maxlength="64" placeholder="如 DeepSeek V3"></div><div class="form-group"><label class="form-label">模型标识</label><input class="form-input" v-model="costEdit.identifier" disabled :style="{color:'var(--c-text-muted)',background:'var(--c-surface-alt)'}"></div></div>
        <div class="form-row" style="margin-bottom:16px;"><div class="form-group"><label class="form-label">提供商</label><select class="form-select" v-model="costEdit.provider"><option value="deepseek">深度求索</option><option value="anthropic">Anthropic</option><option value="openai">OpenAI</option><option value="internal">内部模型</option><option value="other">其他</option></select></div><div class="form-group"><label class="form-label">状态</label><div style="display:flex;align-items:center;height:38px;"><label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.enabled?'var(--c-accent)':'#d1d5db',position:'relative',transition:'background .2s'}"><span style="position:absolute;top:2px;width:14px;height:14px;borderRadius:50%;background:#fff;transition:left .2s;boxShadow:0 1px 3px rgba(0,0,0,.15)" :style="{left:costEdit.enabled?'16px':'2px'}"></span></span><span style="font-size:12px;">{{costEdit.enabled?'启用':'停用'}}</span></label></div></div></div>
        <!-- 计费与计价 -->
        <div style="border:1px solid var(--c-border);border-radius:8px;margin-bottom:12px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.zap" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;color:var(--c-accent);"></span>计费与计价</div>
          <div style="padding:14px;">
            <div class="form-group" style="margin-bottom:12px;"><label class="form-label">计费模式 <span style="color:var(--c-danger);">*</span></label>
              <select class="form-select" v-model="costEdit.pricing_mode" @change="onPricingModeChange" style="width:100%;"><option value="token">Token 计量 — 按输入/输出 Token 分别计价</option><option value="token_media">Token + 多媒体混合计量 — 同时支持图片计费</option><option value="request">按请求计量 — 按 API 调用次数计费</option><option value="duration">按推理时长计量 — 按 GPU 推理耗时计费</option><option value="periodic">周期定额计费 — 固定周期分摊硬件成本</option></select></div>
            <div style="border-top:1px dashed var(--c-border-light);padding-top:12px;">
              <div v-if="costEdit.pricing_mode==='token'||costEdit.pricing_mode==='token_media'">
                <div class="form-row"><div class="form-group"><label class="form-label">输入单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 百万 tokens</div></label><input class="form-input" type="number" v-model.number="costEdit.input_price" min="0" step="0.00001" placeholder="如 1.0"></div><div class="form-group"><label class="form-label">输出单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 百万 tokens</div></label><input class="form-input" type="number" v-model.number="costEdit.output_price" min="0" step="0.00001" placeholder="如 2.0"></div></div>
                <div v-if="costEdit.pricing_mode==='token_media'" class="form-group"><label class="form-label">图片单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 张</div></label><input class="form-input" type="number" v-model.number="costEdit.image_price" min="0" step="0.00001" placeholder="如 0.02" style="max-width:260px;"></div>
              </div>
              <div v-if="costEdit.pricing_mode==='request'" class="form-group"><label class="form-label">请求单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 次</div></label><input class="form-input" type="number" v-model.number="costEdit.request_price" min="0" step="0.00001" placeholder="如 0.01" style="max-width:260px;"></div>
              <div v-if="costEdit.pricing_mode==='duration'" class="form-group"><label class="form-label">推理单价<div style="font-size:10px;color:var(--c-text-muted);">元 / 秒</div></label><input class="form-input" type="number" v-model.number="costEdit.duration_price" min="0" step="0.00001" placeholder="如 0.0001" style="max-width:260px;"></div>
              <div v-if="costEdit.pricing_mode==='periodic'" class="form-group"><label class="form-label">周期固定成本<div style="font-size:10px;color:var(--c-text-muted);">元 / 月</div></label><input class="form-input" type="number" v-model.number="costEdit.periodic_cost" min="0" step="0.01" placeholder="如 2000" style="max-width:260px;"></div>
            </div>
          </div>
        </div>
        <!-- 预算与超限管控 -->
        <div style="border:1px solid var(--c-border);border-radius:8px;">
          <div style="font-weight:600;font-size:12px;padding:8px 12px;border-bottom:1px solid var(--c-border-light);background:var(--c-surface-alt);display:flex;align-items:center;gap:6px;"><span v-html="app.icons.chart" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;margin-right:4px;color:var(--c-accent);"></span>预算与超限管控</div>
          <div style="padding:14px;">
            <div class="form-row"><div class="form-group"><label class="form-label">预算周期</label><select class="form-select" v-model="costEdit.budget_period"><option value="monthly">月度</option><option value="weekly">每周</option><option value="daily">每日</option></select></div><div class="form-group"><label class="form-label">预算上限 <span style="color:var(--c-danger);">*</span></label><input class="form-input" type="number" v-model.number="costEdit.budget_limit" min="0" step="0.01" placeholder="0.00"></div></div>
            <!-- 预警阈值 -->
            <div style="border:1px solid var(--c-border-light);border-radius:6px;padding:10px;margin-top:10px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.warn_enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.warn_enabled?'var(--c-accent)':'#d1d5db',position:'relative'}"><span style="position:absolute;top:2px;width:14px;height:14px;borderRadius:50%;background:#fff;boxShadow:'0 1px 3px rgba(0,0,0,.15)'" :style="{left:costEdit.warn_enabled?'16px':'2px'}"></span></span></label>
                <span style="font-size:12px;font-weight:500;">预警阈值</span>
                <select v-if="costEdit.warn_enabled" v-model="costEdit.warn_type" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;"><option value="percent">按百分比</option><option value="fixed">按固定金额</option></select>
                <input v-if="costEdit.warn_enabled" v-model.number="costEdit.warn_value" type="number" :placeholder="costEdit.warn_type==='percent'?'80':'500'" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;">
                <span v-if="!costEdit.warn_enabled" style="font-size:11px;color:var(--c-text-muted);">未启用</span>
              </div>
              <div v-if="costEdit.warn_enabled" style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--c-border-light);">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;"><span style="font-size:11px;font-weight:500;">通知渠道</span>
                  <label v-for="ch in alertChannels" :key="ch.type" style="display:inline-flex;align-items:center;gap:4px;font-size:11px;cursor:pointer;" :style="{opacity:(!ch.enabled||ch.connected===false)?'.4':'1'}"><input type="checkbox" :value="ch.type" v-model="costEdit.warn_channels" :disabled="!ch.enabled||ch.connected===false"> {{ch.name}}</label>
                </div>
                <div style="margin-top:8px;"><span style="font-size:11px;font-weight:500;display:block;margin-bottom:3px;">通知模版</span><textarea v-model="costEdit.warn_template" rows="2" style="width:100%;padding:6px 8px;border:1px solid var(--c-border);border-radius:6px;font-size:11px;font-family:SF Mono,monospace;" :placeholder="warnTplHint"></textarea><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;"><span v-pre>变量: {{name}} {{pct}} {{cost}} {{budget}}</span></div></div>
              </div>
            </div>
            <!-- 限额阈值 -->
            <div style="border:1px solid var(--c-border-light);border-radius:6px;padding:10px;margin-top:8px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;"><input type="checkbox" v-model="costEdit.limit_enabled" style="display:none;"><span :style="{display:'inline-block',width:'32px',height:'18px',borderRadius:'9px',background:costEdit.limit_enabled?'var(--c-accent)':'#d1d5db',position:'relative'}"><span style="position:absolute;top:2px;width:14px;height:14px;borderRadius:50%;background:#fff;boxShadow:'0 1px 3px rgba(0,0,0,.15)'" :style="{left:costEdit.limit_enabled?'16px':'2px'}"></span></span></label>
                <span style="font-size:12px;font-weight:500;">限额阈值</span>
                <select v-if="costEdit.limit_enabled" v-model="costEdit.limit_type" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;"><option value="percent">按百分比</option><option value="fixed">按固定金额</option></select>
                <input v-if="costEdit.limit_enabled" v-model.number="costEdit.limit_value" type="number" :placeholder="costEdit.limit_type==='percent'?'100':'1000'" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:100px;">
                <span v-if="!costEdit.limit_enabled" style="font-size:11px;color:var(--c-text-muted);">未启用</span>
              </div>
              <div v-if="costEdit.limit_enabled" style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--c-border-light);">
                <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px;"><span style="font-size:11px;font-weight:500;">处置动作</span><select v-model="costEdit.limit_action" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;max-width:200px;"><option value="alert">仅告警</option><option value="throttle">访问限流</option><option value="block">暂停模型调用</option><option value="fallback">自动降级路由</option></select></div>
                <div v-if="costEdit.limit_action==='alert'" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;"><span style="font-size:11px;font-weight:500;">通知渠道</span>
                  <label v-for="ch in alertChannels" :key="ch.type" style="display:inline-flex;align-items:center;gap:4px;font-size:11px;cursor:pointer;" :style="{opacity:(!ch.enabled||ch.connected===false)?'.4':'1'}"><input type="checkbox" :value="ch.type" v-model="costEdit.limit_channels" :disabled="!ch.enabled||ch.connected===false"> {{ch.name}}</label>
                </div>
                <div v-if="costEdit.limit_action==='alert'" style="margin-bottom:6px;"><span style="font-size:11px;font-weight:500;display:block;margin-bottom:3px;">通知模版</span><textarea v-model="costEdit.limit_template" rows="2" style="width:100%;padding:6px 8px;border:1px solid var(--c-border);border-radius:6px;font-size:11px;font-family:SF Mono,monospace;" :placeholder="limitTplHint"></textarea><div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;"><span v-pre>变量: {{name}} {{pct}} {{cost}} {{budget}} {{action}}</span></div></div>
                <div v-if="costEdit.limit_action==='throttle'" style="padding:8px 12px;background:#fffbeb;border-radius:6px;border:1px dashed #fcd34d;margin-bottom:6px;"><div style="display:flex;align-items:center;gap:10px;"><span style="font-size:11px;font-weight:500;">限流速率</span><input v-model.number="costEdit.throttle_rps" type="number" min="0.1" step="0.1" style="padding:3px 6px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><span style="font-size:11px;color:var(--c-text-muted);">次/秒</span></div><div style="font-size:10px;color:var(--c-text-muted);margin-top:4px;">💡 建议设为正常 QPS 的 50%~80% <button class="btn btn-xs" @click="estimateCurrentQps" :disabled="costQpsEstimating" style="font-size:10px;padding:1px 8px;margin:0 4px;border-color:var(--c-accent);color:var(--c-accent);">{{costQpsEstimating?'估算中...':'估算当前QPS'}}</button><span v-if="costEditQpsEst!=='—'">→ {{costEditQpsEst}} 次/时 (近{{costEditQpsWindow}}分钟)</span></div></div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="modal-footer"><span v-if="costFormError" style="font-size:12px;color:var(--c-danger);">{{costFormError}}</span><span v-else></span><div style="display:flex;gap:8px;"><button class="btn btn-sm" @click="costEdit=null">取消</button><button class="tool-btn tool-btn-primary" @click="saveCost">{{costEdit.id?'保存修改':'创建模型'}}</button></div></div>
    </div></div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import * as echarts from 'echarts'
import CostOctopus from '../components/CostOctopus.vue'

const app = useAppStore()

const alertChannels = ref([])
const costModels = ref([]); const costStats = ref({ total_calls: 0 }); const costEdit = ref(null)
const costPickedModel = ref(''); const availableModels = ref([]); const costFormError = ref('')
const costFilter = ref(''); const costProvFilter = ref(''); const costModeFilter = ref(''); const costSearch = ref('')
const costPage = ref(1); const costPageSize = 10; const costSelectedIds = ref([])
const selectedCostId = ref(''); const costDetail = ref(null); const costDetailTab = ref('basic')
const costSettleOpen = ref(false); const costRecords = ref([]); const costRecordDays = ref(7)
const costQpsEstimating = ref(false); const costQpsRecords = ref(null)

async function loadCostRecords() {
  if (!selectedCostId.value) return
  const ident = costDetail.value?.identifier || selectedCostId.value
  try { const res = await (await app.api('/api/v1/cost/models/' + ident + '/records?days=' + costRecordDays.value + '&limit=2000')).json(); costRecords.value = res.records || []; setTimeout(renderCostCharts, 200) } catch (e) { costRecords.value = [] }
}
async function estimateCurrentQps() {
  costQpsEstimating.value = true
  try { const ident = costEdit.value?.identifier; if (!ident) return; const res = await (await app.api('/api/v1/cost/models/' + ident + '/records?days=30&limit=2000')).json(); costQpsRecords.value = res.records || [] } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ }
  costQpsEstimating.value = false
}
const filteredCostModels = computed(() => {
  let l = costModels.value
  if (costFilter.value === 'enabled') l = l.filter(m => m.enabled)
  else if (costFilter.value === 'disabled') l = l.filter(m => !m.enabled)
  else if (costFilter.value === 'alert') l = l.filter(m => m.warn_enabled && (m.budget_usage_pct || 0) >= (m.warn_value || 80))
  if (costProvFilter.value) l = l.filter(m => m.provider === costProvFilter.value)
  if (costModeFilter.value) l = l.filter(m => m.pricing_mode === costModeFilter.value)
  if (costSearch.value) { const q = costSearch.value.toLowerCase(); l = l.filter(m => m.name.toLowerCase().includes(q)) }
  return l
})
const pagedCostModels = computed(() => { const s = (costPage.value - 1) * costPageSize; return filteredCostModels.value.slice(s, s + costPageSize) })
const costTotalPages = computed(() => Math.max(1, Math.ceil(filteredCostModels.value.length / costPageSize)))
const costTotal = computed(() => (Array.isArray(costModels.value) ? costModels.value : []).reduce((s, m) => s + (m.month_cost || 0), 0))
const costBudgetPct = computed(() => { const arr = Array.isArray(costModels.value) ? costModels.value : []; const totalCost = arr.reduce((s, m) => s + (m.month_cost || 0), 0); const totalBudget = arr.reduce((s, m) => s + ((m.budget_limit || m.monthly_budget || 0)), 0); return totalBudget > 0 ? totalCost / totalBudget * 100 : 0 })
const costAlertCount = computed(() => (Array.isArray(costModels.value) ? costModels.value : []).filter(m => m.warn_enabled && (m.budget_usage_pct || 0) >= (m.warn_value || 80)).length)
const costRecordsTotalCost = computed(() => { const rs = costRecords.value; if (!rs || !rs.length) return '0'; const t = rs.reduce((s, r) => s + (r.cost || 0), 0); return t.toFixed(4) })
const costRecordsTotalCalls = computed(() => { const rs = costRecords.value; return rs && rs.length ? rs.length : 0 })
const costRecordsTotalTokens = computed(() => { const rs = costRecords.value; if (!rs || !rs.length) return '0 tokens'; const t = rs.reduce((s, r) => s + (r.input_tokens || 0) + (r.output_tokens || 0), 0); return t >= 1000 ? (t / 1000).toFixed(1) + 'k tokens' : t + ' tokens' })
function costProvLabel(p) { const m = { deepseek: '深度求索', anthropic: 'Anthropic', openai: 'OpenAI', internal: '内部模型', other: '其他' }; return m[p] || p || '—' }
function costPricingLabel(p) { const m = { token: 'Token 计量', token_media: 'Token+多媒体', request: '按请求计量', duration: '按推理时长', periodic: '周期定额' }; return m[p] || p || '—' }
const warnTplHint = '模型 {{name}} 已达预警线 {{pct}}%，当前花费 {{cost}}，预算上限 {{budget}}'
const limitTplHint = '模型 {{name}} 已达限额 {{pct}}%，当前花费 {{cost}}，预算上限 {{budget}}，处置: {{action}}'
const costEditQpsWindow = computed(() => { const rs = costQpsRecords.value || costRecords.value; if (!rs || !rs.length) return 1440; const times = rs.map(r => new Date(r.created_at).getTime()).filter(Boolean); if (!times.length) return 1440; return Math.round((Math.max(...times) - Math.min(...times)) / 60000) || 1440 })
const costEditQpsEst = computed(() => { const rs = costQpsRecords.value; if (!rs || !rs.length) return '—'; const w = costEditQpsWindow.value; const h = w / 60; const rate = rs.length / h; return rate >= 0.1 ? rate.toFixed(1) : '<0.1' })

async function toggleCostModel(m) {
  try { m.enabled = !m.enabled; await app.api('/api/v1/cost/models/' + m.id, { method: 'PUT', body: { enabled: m.enabled } }); loadCost() } catch (e) { m.enabled = !m.enabled; app.t('操作失败', 'error') }
}

async function loadCost() {
  try { const d = await (await app.api('/api/v1/cost/models')).json(); costModels.value = Array.isArray(d) ? d : (d.models || d.data || []) } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ }
  try { const s = await (await app.api('/api/v1/cost/stats')).json(); costStats.value = s || {} } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ }
  try { const ml = await (await app.api('/api/v1/extraction/models')).json(); const arr = Array.isArray(ml) ? ml : (ml.models || ml.data || []); availableModels.value = arr.map(m => ({ ...m, identifier: m.id, has_pricing: (Array.isArray(costModels.value) ? costModels.value : []).some(c => c.id === m.id) })) } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ }
  try { const cr = await app.api('/api/v1/alerts/channels'); const cj = await cr.json(); alertChannels.value = (cj.channels || []).filter(c => c && c.type) } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ }
}
function openCostEdit(m) {
  costFormError.value = ''; costPickedModel.value = ''; costSettleOpen.value = false
  costEdit.value = m ? reactive(JSON.parse(JSON.stringify({ ...m, pricing_mode: m.pricing_mode || 'token', budget_period: m.budget_period || 'monthly', budget_limit: m.budget_limit || 0, input_price: m.input_price || 0, output_price: m.output_price || 0, warn_enabled: m.warn_enabled || false, warn_type: m.warn_type || 'percent', warn_value: m.warn_value || 80, warn_channels: m.warn_channels || [], warn_template: m.warn_template || '', limit_enabled: m.limit_enabled || false, limit_type: m.limit_type || 'percent', limit_value: m.limit_value || 100, limit_action: m.limit_action || 'alert', limit_channels: m.limit_channels || [], limit_template: m.limit_template || '', throttle_rps: m.throttle_rps || 1, provider: m.provider || 'deepseek', enabled: m.enabled !== false }))) : reactive({ id: '', identifier: '', name: '', pricing_mode: 'token', budget_period: 'monthly', budget_limit: 0, input_price: 0, output_price: 0, warn_enabled: false, warn_type: 'percent', warn_value: 80, warn_channels: [], warn_template: '', limit_enabled: false, limit_type: 'percent', limit_value: 100, limit_action: 'alert', limit_channels: [], limit_template: '', throttle_rps: 1, provider: 'deepseek', enabled: true })
}
function onPricingModeChange() {}
function onPickCostModel() { const m = availableModels.value.find(x => x.identifier === costPickedModel.value); if (m) { costEdit.value.name = m.name; costEdit.value.identifier = m.identifier; costEdit.value.provider = m.provider || 'deepseek' } }
async function saveCost() { const c = JSON.parse(JSON.stringify(costEdit.value)); delete c._init; const isNew = !c.id; if (!c.name) { costFormError.value = '请输入模型名称'; return }; try { await app.api(isNew ? '/api/v1/cost/models' : '/api/v1/cost/models/' + c.identifier, { method: isNew ? 'POST' : 'PUT', body: c }); costEdit.value = null; loadCost() } catch (e) { costFormError.value = e.message || '保存失败' } }

// Charts
let _costChartInstances = []
function disposeCostCharts() { _costChartInstances.forEach(c => { try { c.dispose() } catch (e) { /* 静默忽略：原行为，失败时保持原状、不打断渲染 */ } }); _costChartInstances = [] }
function renderCostCharts() {
  if (!echarts) return; disposeCostCharts(); const records = costRecords.value; if (!records || !records.length) return
  const dayMap = {}; records.forEach(r => { const d = (r.created_at || '').slice(0, 10); if (!dayMap[d]) dayMap[d] = { cost: 0, calls: 0, input: 0, output: 0 }; dayMap[d].cost += r.cost || 0; dayMap[d].calls += 1; dayMap[d].input += r.input_tokens || 0; dayMap[d].output += r.output_tokens || 0 })
  const days = Object.keys(dayMap).sort(); const dayLabels = days.map(d => d.slice(5))
  const el1 = document.getElementById('costTrendChart'); if (el1) { const c1 = echarts.init(el1); _costChartInstances.push(c1); c1.setOption({ tooltip: { trigger: 'axis', formatter: p => p[0].axisValue + '<br/>成本: ¥' + p[0].value.toFixed(4) }, grid: { top: 28, left: 60, right: 18, bottom: 28 }, xAxis: { type: 'category', data: dayLabels, axisLabel: { fontSize: 9 } }, yAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: '¥{value}' }, splitLine: { lineStyle: { color: '#f3f4f6' } } }, series: [{ type: 'bar', data: days.map(d => +dayMap[d].cost.toFixed(4)), itemStyle: { color: '#3b82f6' }, barWidth: 20 }] }) }
  const el2 = document.getElementById('costCallChart'); if (el2) { const c2 = echarts.init(el2); _costChartInstances.push(c2); c2.setOption({ tooltip: { trigger: 'axis', formatter: p => p[0].axisValue + '<br/>调用: ' + p[0].value + ' 次' }, grid: { top: 28, left: 56, right: 18, bottom: 28 }, xAxis: { type: 'category', data: dayLabels, axisLabel: { fontSize: 9 } }, yAxis: { type: 'value', minInterval: 1, axisLabel: { fontSize: 9, formatter: '{value} 次' }, splitLine: { lineStyle: { color: '#f3f4f6' } } }, series: [{ type: 'line', data: days.map(d => dayMap[d].calls), smooth: true, symbol: 'circle', symbolSize: 5, lineStyle: { color: '#3b82f6', width: 2 }, itemStyle: { color: '#3b82f6' }, areaStyle: { color: 'rgba(59,130,246,.08)' } }] }) }
  const el3 = document.getElementById('costTokenChart'); if (el3) { const c3 = echarts.init(el3); _costChartInstances.push(c3); c3.setOption({ tooltip: { trigger: 'axis', formatter: ps => { let h = ps[0].axisValue; ps.forEach(p => { h += '<br/>' + p.marker + ' ' + p.seriesName + ': ' + (p.value >= 1000 ? (p.value / 1000).toFixed(1) + 'k' : p.value) }); return h } }, grid: { top: 28, left: 56, right: 14, bottom: 28 }, xAxis: { type: 'category', data: dayLabels, axisLabel: { fontSize: 9 } }, yAxis: { type: 'value', axisLabel: { fontSize: 9, formatter: v => v >= 1000 ? (v / 1000).toFixed(0) + 'k' : v }, splitLine: { lineStyle: { color: '#f3f4f6' } } }, series: [{ name: '输入', type: 'bar', stack: 'tokens', data: days.map(d => dayMap[d].input), itemStyle: { color: '#3b82f6' }, barWidth: 14 }, { name: '输出', type: 'bar', stack: 'tokens', data: days.map(d => dayMap[d].output), itemStyle: { color: '#93c5fd' }, barWidth: 14 }] }) }
}

onUnmounted(() => { disposeCostCharts() })

defineExpose({ loadCost })
</script>

<style scoped>
.tab-content{display:flex;flex-direction:column;flex:1;min-height:0;gap:12px}
h2{font-size:20px;font-weight:700;margin:0}
h2+p{font-size:12px;color:var(--c-text-muted);margin:4px 0 0}
</style>
