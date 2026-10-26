<template>
  <div class="main-header"><div><h2>数据审校</h2><p>对照原文逐条审校提取结果 · ↑↓ 切换 · Enter 通过 · R 驳回 · T 转派</p></div><div style="display:flex;align-items:center;gap:8px;"><button class="tool-btn tool-btn-primary" @click="app.activeTab='sys';app.sysTab='review'" title="跳转审核规则配置" style="box-shadow:0 4px 14px rgba(79,110,247,.25);transition:all .2s;" @mouseenter="e=>{e.currentTarget.style.transform='translateY(-1px)';e.currentTarget.style.boxShadow='0 6px 20px rgba(79,110,247,.35)'}" @mouseleave="e=>{e.currentTarget.style.transform='';e.currentTarget.style.boxShadow='0 4px 14px rgba(79,110,247,.25)'}"><span v-html="app.icons.settings" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>审核配置</button></div></div>
  <div class="main-body" style="padding:12px 16px;">
    <div style="display:flex;gap:10px;height:100%;">
      <!-- LEFT: 树形审校列表 -->
      <div class="rd-left" style="flex:0 0 300px;display:flex;flex-direction:column;overflow:hidden;min-width:200px;">
        <div style="display:flex;gap:0;padding:4px 8px;border-bottom:1px solid var(--c-border-light);flex-shrink:0;">
          <div v-for="f in [{v:'',l:'全部'},{v:'pending',l:'待审核'},{v:'approved',l:'已通过'},{v:'rejected',l:'已驳回'}]" :key="f.v" @click="statusFilter=f.v;page=1" style="flex:1;text-align:center;padding:4px 0;font-size:11px;cursor:pointer;border-radius:4px;transition:all .15s;" :style="{background:statusFilter===f.v?'var(--c-accent-light)':'',color:statusFilter===f.v?'var(--c-accent)':'var(--c-text-muted)',fontWeight:statusFilter===f.v?600:400}">{{f.l}}</div>
        </div>
        <div style="display:flex;gap:0;padding:2px 8px 4px;border-bottom:1px solid var(--c-border-light);flex-shrink:0;">
          <div v-for="f in [{v:'',l:'全部'},{v:'sensitive',l:'🛡 敏感'},{v:'sample',l:'🔍 抽样'},{v:'rule',l:'📋 规则'}]" :key="'r'+f.v" @click="ruleFilter=f.v;page=1" style="flex:1;text-align:center;padding:3px 0;font-size:10.5px;cursor:pointer;border-radius:4px;transition:all .15s;" :style="{background:ruleFilter===f.v?'rgba(139,92,246,.1)':'',color:ruleFilter===f.v?'#7c3aed':'var(--c-text-muted)',fontWeight:ruleFilter===f.v?600:400}">{{f.l}}</div>
        </div>
        <div style="display:flex;gap:4px;padding:6px 8px;border-bottom:1px solid var(--c-border-light);flex-shrink:0;">
          <div style="position:relative;flex:1;"><input class="form-input" v-model="search" @input="page=1" placeholder="搜索任务/文档..." style="width:100%;padding:5px 8px 5px 24px;font-size:11px;border-radius:6px;"><span v-html="app.icons.search" style="position:absolute;left:6px;top:50%;transform:translateY(-50%);width:12px;height:12px;display:inline-flex;align-items:center;justify-content:center;color:var(--c-text-muted);"></span></div>
          <button class="btn btn-xs" @click="expandAll" style="font-size:10px;border-color:#10b981;color:#10b981;">展开</button>
          <button class="btn btn-xs" @click="collapseAll" style="font-size:10px;border-color:#f59e0b;color:#f59e0b;">收起</button>
          <button class="btn btn-xs" @click="myOnly=!myOnly;page=1" :style="{fontSize:'10px',borderColor:'#8b5cf6',color:'#8b5cf6',background:myOnly?'rgba(139,92,246,.1)':''}">我的</button>
        </div>
        <div class="col-scroll" style="flex:1;">
          <template v-for="g in pagedTree" :key="g.task.id">
            <div style="display:flex;align-items:center;height:44px;padding:0 12px;cursor:pointer;border-bottom:1px solid var(--c-border-light);gap:8px;user-select:none;" :style="{background:g.pendingCount===0?'#f9fafb':'var(--c-surface-alt)',opacity:g.pendingCount===0?.6:1}" @click="toggleExpand(g.task.id)" @contextmenu.prevent="ctxTask($event,g)">
              <span v-html="expanded[g.task.id]?(app.icons.chevronDown||'▼'):(app.icons.chevronRight||'▶')" style="width:10px;height:10px;display:inline-flex;align-items:center;flex-shrink:0;color:var(--c-text-muted);"></span>
              <input type="checkbox" :checked="taskChecked(g)" :indeterminate="taskPartial(g)" @click.stop="toggleTask(g)" style="width:13px;height:13px;flex-shrink:0;">
              <span v-html="expanded[g.task.id]?(app.icons.folderOpen||'📂'):(app.icons.folder||'📁')" style="width:14px;height:14px;display:inline-flex;align-items:center;flex-shrink:0;color:var(--c-accent);"></span>
              <span style="font-weight:500;font-size:12.5px;color:var(--c-text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0;" :title="g.task.name">{{g.task.name}}</span>
              <span style="font-size:10px;white-space:nowrap;flex-shrink:0;" :style="{color:g.pendingCount>=5?'#f59e0b':g.pendingCount===0?'#8c8c8c':'#666'}">{{g.pendingCount===0?'已办结':'待审：'+g.pendingCount+'/'+g.totalCount}}</span>
            </div>
            <template v-if="expanded[g.task.id]||(search&&search.trim())">
              <div v-for="c in g.children" :key="c.id" @click="!isLockedByOther(c)&&select(c)" @contextmenu.prevent="ctxDoc($event,c)" :style="{padding:'0 12px 0 36px',cursor:isLockedByOther(c)?'not-allowed':'pointer',opacity:isLockedByOther(c)?0.6:1,borderLeft:'2px solid var(--c-border-light)',borderBottom:'1px solid '+(selected&&selected.id===c.id?'var(--c-accent)':'var(--c-border-light)'),background:selected&&selected.id===c.id?'var(--c-accent-light)':''}">
                <div style="display:flex;align-items:center;gap:8px;height:36px;">
                  <input type="checkbox" :checked="selectedIds.indexOf(c.id)>=0" :disabled="isLockedByOther(c)" @click.stop="toggleChild(c.id)" style="width:13px;height:13px;flex-shrink:0;">
                  <span v-html="app.icons.file||'📄'" style="width:12px;height:12px;display:inline-flex;align-items:center;flex-shrink:0;color:var(--c-text-muted);"></span>
                  <span style="font-weight:400;font-size:11.5px;color:var(--c-text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0;" :title="docName(c)">{{docName(c)}}</span>
                  <span v-if="c.rule_id" :style="{fontSize:'9px',padding:'1px 5px',borderRadius:'8px',fontWeight:500,flexShrink:0,background:badgeInfo(c.rule_id).bg,color:badgeInfo(c.rule_id).fg,border:'1px solid '+badgeInfo(c.rule_id).border}">{{badgeInfo(c.rule_id).label}}</span>
                  <span v-if="c.status!=='pending'" :style="{fontSize:'9px',padding:'1px 5px',borderRadius:'8px',fontWeight:500,flexShrink:0,background:stBg(c.status),color:stFg(c.status)}">{{stLabel(c.status)}}</span>
                  <span style="font-size:9px;color:var(--c-text-muted);flex-shrink:0;">{{relTime(c.created_at)}}</span>
                </div>
                <div v-if="c.status==='rejected'&&c.reject_reason" style="padding:0 0 6px 48px;font-size:10px;color:#dc2626;">驳回原因：{{c.reject_reason}}</div>
              </div>
            </template>
          </template>
          <div v-if="pagedTree.length===0" style="text-align:center;padding:40px 16px;color:var(--c-text-muted);font-size:13px;">{{loading?'加载中...':(search?'无匹配':((ruleFilter||statusFilter!=='pending')?'该筛选下暂无记录':'暂无待审 🎉'))}}</div>
        </div>
        <div v-if="selectedIds.length>0" style="display:flex;gap:6px;padding:6px 8px;border-top:1px solid var(--c-border-light);background:var(--c-accent-light);flex-shrink:0;">
          <span style="font-size:11px;font-weight:600;color:var(--c-accent);flex:1;">已选 {{selectedIds.length}}</span>
          <button class="btn btn-xs" @click="batchApprove" style="border-color:#10b981;color:#10b981;">通过</button>
          <button class="btn btn-xs" @click="batchRejectOpen=true" style="border-color:#ef4444;color:#ef4444;">驳回</button>
        </div>
        <div v-if="totalPages>1" style="display:flex;justify-content:center;gap:4px;padding:6px 0;border-top:1px solid var(--c-border-light);flex-shrink:0;">
          <button class="btn btn-xs" :disabled="page<=1" @click="page--">‹</button>
          <span style="font-size:10px;padding:2px 6px;color:var(--c-text-muted);">{{page}}/{{totalPages}}</span>
          <button class="btn btn-xs" :disabled="page>=totalPages" @click="page++">›</button>
        </div>
      </div>
      <div class="col-divider" @mousedown="startColResize($event,'left')"></div>
      <!-- RIGHT -->
      <div v-if="!selected" style="flex:1;display:flex;align-items:center;justify-content:center;background:var(--c-surface);border-radius:10px;border:1px dashed var(--c-border);overflow:hidden;"><review-octopus :pending-count="badgeCount"></review-octopus></div>
      <template v-if="selected&&previewResult">
        <div class="rd-main" style="flex:1;display:flex;flex-direction:column;overflow:hidden;min-width:0;position:relative;">
          <div style="display:flex;align-items:center;justify-content:space-between;padding:0 0 6px;flex-shrink:0;">
            <div style="display:flex;align-items:center;gap:8px;min-width:0;">
              <span style="font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{{taskName(selected.task_id)}}</span>
              <span v-if="selected.rule_id" :style="{fontSize:'9px',padding:'1px 6px',borderRadius:'8px',fontWeight:600,flexShrink:0,background:badgeInfo(selected.rule_id).bg,color:badgeInfo(selected.rule_id).fg,border:'1px solid '+badgeInfo(selected.rule_id).border}">{{badgeInfo(selected.rule_id).label}}</span>
            </div>
            <span style="font-size:10px;color:var(--c-text-muted);">{{docName(selected)}}</span>
          </div>
          <div v-if="interceptBanner" style="display:flex;align-items:center;gap:8px;padding:8px 12px;border-radius:8px;margin-bottom:6px;flex-shrink:0;font-size:12px;" :style="{background:interceptBanner.type==='sensitive'?'#fef2f2':'#f5f3ff',border:'1px solid '+(interceptBanner.type==='sensitive'?'#fecaca':'#ddd6fe'),color:interceptBanner.type==='sensitive'?'#b91c1c':'#6d28d9'}">
            <span style="font-weight:700;flex-shrink:0;">{{interceptBanner.type==='sensitive'?'🛡':'🔍'}} {{interceptBanner.title}}</span>
            <span style="flex:1;font-size:11.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="interceptBanner.text">{{interceptBanner.text}}</span>
          </div>
          <div class="result-three" style="flex:1;min-height:0;">
            <div class="col-original"><div class="col-header"><span class="col-title"><span v-html="app.icons.database" style="width:13px;height:13px;display:inline-flex;"></span> 原文</span></div><div class="col-scroll" style="font-size:13px;line-height:1.8;color:var(--c-text);white-space:pre-wrap;word-break:break-word;padding:10px"><span v-html="sourceHighlight||showHighlightedSource"></span></div></div>
            <div class="col-divider" @mousedown="startColResize($event,'mid1')"></div>
            <div class="col-fields"><div class="col-header"><span class="col-title"><span v-html="app.icons.robot" style="width:13px;height:13px;display:inline-flex;"></span> {{isMarkdownMode?'输出渲染':'提取字段'}}</span><span style="font-size:10px;color:var(--c-text-muted);margin-left:8px;">{{previewResult.status}}</span><span style="flex:1;"></span><button class="tool-btn" @click="previewEdit=!previewEdit" style="height:22px;font-size:10px;margin-right:4px;display:flex;align-items:center;gap:3px;"><span v-html="app.icons.edit" style="width:10px;height:10px;display:inline-flex;"></span>{{previewEdit?'取消':'编辑'}}</button><button v-if="isMarkdownMode&&previewEdit" class="tool-btn" @click="saveResultEdit()" style="height:22px;font-size:10px;display:flex;align-items:center;gap:3px;"><span v-html="app.icons.save" style="width:10px;height:10px;display:inline-flex;color:var(--c-fg-blue);"></span>保存</button></div><div class="col-scroll" style="padding:10px">
              <template v-if="isMarkdownMode">
                <div v-if="!previewEdit" class="markdown-body" v-html="renderedMarkdown" style="font-size:13px;line-height:1.8;color:var(--c-text);padding:4px 0;"></div>
                <textarea v-if="previewEdit" :value="previewResult.raw_response" @input="previewResult.raw_response=$event.target.value;formattedJson=escHtml($event.target.value)" style="width:100%;height:100%;min-height:200px;padding:12px;border:1px solid var(--c-accent);border-radius:6px;font-size:13px;line-height:1.7;background:var(--c-surface);color:var(--c-text);resize:none;font-family:SF Mono,monospace;box-sizing:border-box;display:block;"></textarea>
              </template>
              <template v-else v-for="g in previewFieldDefs" :key="g.group||'__flat__'">
                <div v-if="g.group" class="field-group-title">{{g.group}}</div>
                <template v-if="!g.isArray">
                  <div v-for="f in g.fields" :key="f.name" class="field-item" @mouseenter="hoverField=f.name" @mouseleave="hoverField=''">
                    <span class="field-label">{{f.name}}</span>
                    <span v-if="!previewEdit" class="field-value" :class="{expanded:expandedKeys[f.name]}" @click="expandedKeys[f.name]=!expandedKeys[f.name]">{{f.value}}</span>
                    <input v-if="previewEdit" :value="previewResult.extracted[f.name]||f.value" @input="previewResult.extracted[f.name]=$event.target.value" @keydown.enter="saveResultEdit()" style="flex:1;padding:4px 8px;border:1px solid var(--c-accent);border-radius:4px;font-size:12.5px;background:var(--c-accent-light);color:var(--c-text);">
                    <span v-if="previewResult.confidence&&previewResult.confidence[f.name]" class="field-dot" :style="{background:previewResult.confidence[f.name]>0.7?'#27ae60':previewResult.confidence[f.name]>0.4?'#f39c12':'#e74c3c'}" :title="previewResult.confidence[f.name]>0.7?'高置信度':previewResult.confidence[f.name]>0.4?'中置信度，建议核对':'低置信度，请重点核对'"></span>
                    <span @click="highlightInSource(f.value)" v-html="app.icons.search" style="width:14px;height:14px;display:inline-flex;cursor:pointer;flex-shrink:0;transition:all .2s;" :style="{color:activeSearchVal===String(f.value)?'var(--c-accent)':'var(--c-text-muted)',opacity:hoverField===f.name||activeSearchVal===String(f.value)?'1':'.4'}" title="在原文中定位"></span>
                  </div>
                </template>
                <template v-if="g.isArray">
                  <div v-for="arr in g.arrayItems" :key="g.group+'-'+arr.idx"><div class="field-arr-idx">#{{arr.idx}}</div>
                    <div v-for="f in arr.fields" :key="f.name" class="field-item" style="padding-left:22px;" @mouseenter="hoverField=f.name" @mouseleave="hoverField=''">
                      <span class="field-label">{{f.name}}</span>
                      <span v-if="!previewEdit" class="field-value" :class="{expanded:expandedKeys[f.name]}" @click="expandedKeys[f.name]=!expandedKeys[f.name]">{{f.value}}</span>
                      <input v-if="previewEdit" :value="previewResult.extracted[f.name]||f.value" @input="previewResult.extracted[f.name]=$event.target.value" @keydown.enter="saveResultEdit()" style="flex:1;padding:4px 8px;border:1px solid var(--c-accent);border-radius:4px;font-size:12.5px;background:var(--c-accent-light);color:var(--c-text);">
                      <span v-if="previewResult.confidence&&previewResult.confidence[f.name]" class="field-dot" :style="{background:previewResult.confidence[f.name]>0.7?'#27ae60':previewResult.confidence[f.name]>0.4?'#f39c12':'#e74c3c'}" :title="previewResult.confidence[f.name]>0.7?'高置信度':previewResult.confidence[f.name]>0.4?'中置信度，建议核对':'低置信度，请重点核对'"></span>
                      <span @click="highlightInSource(f.value)" v-html="app.icons.search" style="width:14px;height:14px;display:inline-flex;cursor:pointer;flex-shrink:0;transition:all .2s;" :style="{color:activeSearchVal===String(f.value)?'var(--c-accent)':'var(--c-text-muted)',opacity:hoverField===f.name||activeSearchVal===String(f.value)?'1':'.4'}" title="在原文中定位"></span>
                    </div>
                  </div>
                </template>
              </template>
              <div v-if="previewResult.error" style="color:var(--c-danger);font-size:11px;margin-top:8px;">⚠️ {{previewResult.error}}</div>
            </div></div>
            <div class="col-divider" @mousedown="startColResize($event,'mid2')"></div>
            <div class="col-json"><div class="col-header"><span class="col-title" style="color:#a6accd;"><span v-html="isMarkdownMode?app.icons.file:app.icons.json" style="width:13px;height:13px;display:inline-flex;"></span> 模型输出-{{outputTypeLabel}}</span><button class="json-copy" @click="copyJsonOutput">复制</button></div><div class="col-scroll" style="padding:10px"><pre v-html="formattedJson" style="font-family:SF Mono,Fira Code,Consolas,monospace;font-size:12px;line-height:1.7;margin:0;"></pre></div></div>
          </div>
          <!-- Reject drawer -->
          <div v-if="rejectShow" :class="{show:rejectShow}" style="position:absolute;bottom:0;left:0;right:0;background:var(--c-surface);border-top:2px solid #ef4444;z-index:10;padding:12px 16px;display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;justify-content:space-between;"><span style="font-weight:600;font-size:13px;">驳回文档</span><span @click="rejectShow=false" style="cursor:pointer;"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></span></div>
            <textarea ref="rejectTextarea" v-model="rejectReason" placeholder="请填写驳回意见，便于后续复核溯源（选填）" rows="3" style="width:100%;padding:8px;border:1px solid var(--c-border);border-radius:6px;font-size:12px;transition:border-color .15s;" @mouseenter="e=>e.target.style.borderColor='#ef4444'" @mouseleave="e=>e.target.style.borderColor=''" @keydown.escape="rejectShow=false" @keydown.ctrl.enter="rejectConfirm"></textarea>
            <div style="display:flex;justify-content:flex-end;gap:8px;"><button class="btn" @click="rejectShow=false">取消</button><button class="btn btn-danger" @click="rejectConfirm">确认驳回</button></div>
          </div>
          <!-- Transfer drawer -->
          <div v-if="transferShow" :class="{show:transferShow}" style="position:absolute;bottom:0;left:0;right:0;background:var(--c-surface);border-top:2px solid var(--c-accent);z-index:10;padding:12px 16px;display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;justify-content:space-between;"><span style="font-weight:600;font-size:13px;">转派给</span><span @click="transferShow=false" style="cursor:pointer;"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></span></div>
            <input v-model="transferSearch" placeholder="搜索审核员..." style="padding:6px 10px;font-size:12px;border:1px solid var(--c-border);border-radius:6px;">
            <div style="max-height:120px;overflow-y:auto;display:flex;flex-wrap:wrap;gap:4px;"><span v-for="u in transferUsers" :key="u" @click="transferToggle(u)" style="padding:3px 8px;border-radius:12px;font-size:11px;cursor:pointer;transition:all .15s;border:1px solid;" :style="{background:transferIds.indexOf(u)>=0?'var(--c-accent-light)':'',color:transferIds.indexOf(u)>=0?'var(--c-accent)':'var(--c-text-secondary)',borderColor:transferIds.indexOf(u)>=0?'var(--c-accent)':'var(--c-border)'}">{{u}}</span><span v-if="transferUsers.length===0" style="font-size:11px;color:var(--c-text-muted);">无匹配用户</span></div>
            <div style="display:flex;justify-content:flex-end;gap:8px;"><button class="btn" @click="transferShow=false">取消</button><button class="btn btn-primary" @click="transferConfirm" :disabled="transferIds.length===0">确认转派{{transferIds.length?'('+transferIds.length+')':''}}</button></div>
          </div>
          <!-- Action buttons -->
          <div class="rd-actions" style="display:flex;justify-content:center;gap:12px;padding-top:10px;border-top:1px solid var(--c-border-light);flex-shrink:0;position:relative;">
            <template v-if="selected.status==='pending'">
              <button class="tool-btn tool-btn-primary" @click="approve" style="justify-content:center;min-width:100px;">✓ 通过 <span style="font-size:9px;opacity:.5;margin-left:4px;">Enter</span></button>
              <button class="tool-btn" @click="rejectOpen" style="justify-content:center;min-width:100px;color:#dc2626;">✗ 驳回 <span style="font-size:9px;opacity:.5;margin-left:4px;">R</span></button>
              <button class="tool-btn" @click="transferShow=true" style="justify-content:center;min-width:100px;">→ 转派 <span style="font-size:9px;opacity:.5;margin-left:4px;">T</span></button>
              <button class="tool-btn" @click="skip" style="justify-content:center;min-width:100px;font-size:11px;">↓ 跳过 <span style="font-size:9px;opacity:.5;margin-left:4px;">N</span></button>
            </template>
            <template v-else>
              <button class="tool-btn" @click="undo" style="justify-content:center;min-width:100px;font-size:11px;color:var(--c-text-secondary);">↩ 撤回</button>
              <button class="tool-btn" @click="next" style="justify-content:center;min-width:100px;">→ 下一个 <span style="font-size:9px;opacity:.5;margin-left:4px;">↓</span></button>
            </template>
          </div>
        </div>
      </template>
    </div>
  </div>
  <!-- Context menu -->
  <div v-if="ctx.show" @click.stop :style="{position:'fixed',left:ctx.x+'px',top:ctx.y+'px',zIndex:9999,background:'var(--c-surface)',border:'1px solid var(--c-border)',borderRadius:'8px',boxShadow:'0 8px 24px rgba(0,0,0,.12)',padding:'4px',minWidth:'140px'}">
    <div v-if="ctx.isTask && !ctx.renaming" @click="ctxRenameStart" style="padding:6px 12px;font-size:12px;cursor:pointer;border-radius:4px;" @mouseenter="$event.target.style.background='var(--c-surface-alt)'" @mouseleave="$event.target.style.background=''">✏️ 重命名</div>
    <!-- 重命名就地输入（原来是原生 `prompt()`）：菜单本身就是浮层，弹第二个框没道理。
         回车提交、Esc 关闭；⚠️ 必须 `@click.stop` —— 否则点输入框会冒泡到文档上的关闭处理器。 -->
    <div v-if="ctx.isTask && ctx.renaming" style="padding:4px 6px;" @click.stop><input ref="ctxRenameInput" v-model="ctxRenameVal" @keydown.enter="ctxRenameSubmit" @keydown.escape="ctxClose()" placeholder="任务名称" style="width:100%;box-sizing:border-box;padding:3px 6px;font-size:12px;font-family:inherit;border:1px solid var(--c-accent);border-radius:5px;outline:none;background:var(--c-surface);color:var(--c-text);"></div>
    <div v-if="ctx.isTask" @click="ctxExport" style="padding:6px 12px;font-size:12px;cursor:pointer;border-radius:4px;" @mouseenter="$event.target.style.background='var(--c-surface-alt)'" @mouseleave="$event.target.style.background=''">📥 导出CSV</div>
    <div v-if="!ctx.isTask" @click="select(ctx.item);ctxClose()" style="padding:6px 12px;font-size:12px;cursor:pointer;border-radius:4px;" @mouseenter="$event.target.style.background='var(--c-surface-alt)'" @mouseleave="$event.target.style.background=''">📋 查看详情</div>
    <div v-if="!ctx.isTask" @click="ctxClose()" style="padding:6px 12px;font-size:12px;cursor:pointer;border-radius:4px;color:var(--c-text-muted);" @mouseenter="$event.target.style.background='var(--c-surface-alt)'" @mouseleave="$event.target.style.background=''">📄 复制文件名</div>
  </div>
  <!-- Batch reject modal -->
  <div v-if="batchRejectOpen" class="modal-overlay" @click.self="batchRejectOpen=false"><div class="modal-box" style="max-width:420px"><div class="modal-header"><h3>批量驳回 ({{selectedIds.length}})</h3><button class="btn btn-ghost btn-sm" @click="batchRejectOpen=false"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body"><textarea v-model="rejectReason" class="form-textarea" rows="3" placeholder="批量驳回原因"></textarea><div class="modal-actions"><button class="btn" @click="batchRejectOpen=false">取消</button><button class="btn btn-danger" @click="batchRejectConfirm">确认驳回 {{selectedIds.length}}</button></div></div></div></div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import { escHtml, syntaxHighlight, renderMarkdown } from '../lib/render.js'

const app=useAppStore()
const records=ref([]);const selected=ref(null);const search=ref('');const statusFilter=ref('pending');const ruleFilter=ref('');const loading=ref(false)
const page=ref(1);const pageSize=10;const expanded=reactive({});const taskNames=ref({})
const previewResult=ref(null);const rejectShow=ref(false);const rejectReason=ref('');const batchRejectOpen=ref(false)
const myOnly=ref(false);const selectedIds=ref([]);const transferShow=ref(false);const transferSearch=ref('');const transferIds=ref([])
const configs=ref([]);const reviewAuditors=ref([]);const detailTask=ref(null)
const ctx=reactive({show:false,x:0,y:0,item:null,isTask:false,taskGroup:null,renaming:false})
const ctxRenameVal=ref('');const ctxRenameInput=ref(null)

// Preview editing
const previewEdit=ref(false);const hoverField=ref('');const expandedKeys=ref({});const formattedJson=ref('');const sourceHighlight=ref('')
const _matchPositions=ref([]);const _matchIndex=ref(-1);const _lastSearchTerm=ref('');const activeSearchVal=ref('')

let deskMyName='';try{deskMyName=localStorage.getItem('nl2sql_user')||''}catch(e){}

const totalPages=computed(()=>Math.max(1,Math.ceil(tree.value.length/pageSize)))

const tree=computed(()=>{
  let recs=filteredRecords.value;if(!recs.length)return[]
  if(myOnly.value&&deskMyName)recs=recs.filter(r=>r.auditor_username===deskMyName)
  const map={};recs.forEach(r=>{const tid=r.task_id||'_unknown';if(!map[tid])map[tid]={task:{id:tid,name:taskName(tid)},children:[],pendingCount:0,totalCount:0};map[tid].children.push(r);if(r.status==='pending')map[tid].pendingCount++;map[tid].totalCount++})
  return Object.values(map).sort((a,b)=>a.task.name.localeCompare(b.task.name))
})
const filteredRecords=computed(()=>{
  let l=records.value;if(statusFilter.value)l=l.filter(r=>r.status===statusFilter.value)
  if(ruleFilter.value)l=l.filter(r=>ruleFilter.value==='rule'?!(r.rule_id&&['sensitive','sample'].includes(r.rule_id)):r.rule_id===ruleFilter.value)
  if(search.value){const q=search.value.toLowerCase();l=l.filter(r=>(r.source_ref||'').toLowerCase().includes(q))};return l
})
const pagedTree=computed(()=>{const s=(page.value-1)*pageSize;return tree.value.slice(s,s+pageSize)})
const badgeCount=computed(()=>records.value.filter(r=>r.status==='pending').length)
const transferUsers=computed(()=>{if(!transferSearch.value)return reviewAuditors.value.map(a=>a.username);const q=transferSearch.value.toLowerCase();return reviewAuditors.value.filter(a=>a.username.toLowerCase().includes(q)).map(a=>a.username)})

const isMarkdownMode=computed(()=>{
  if(!previewResult.value)return false;const raw=previewResult.value.raw_response||'';if(!raw.trim())return false
  try{const p=JSON.parse(raw);if(typeof p==='object'&&p!==null)return false}catch(e){}
  const keys=Object.keys(previewResult.value.extracted||{});if(keys.length===1&&keys[0]==='_raw_output')return true
  return !configs.value.find(x=>x.id===detailTask.value?.config_id&&x.fields&&x.fields.length)
})
const outputTypeLabel=computed(()=>isMarkdownMode.value?'MD':'JSON')
// 消毒在 lib/render.js::renderMarkdown 里（照抄 agent 前端那套双层 + fail-closed）
const renderedMarkdown=computed(()=>{if(!isMarkdownMode.value)return'';return renderMarkdown(previewResult.value?.raw_response||'')})

const previewFieldDefs=computed(()=>{
  if(!previewResult.value)return[];const ext=previewResult.value.extracted||{};const cfg=configs.value.find(x=>x.id===detailTask.value?.config_id)
  if(cfg&&cfg.fields&&cfg.fields.length>0){const fs=cfg.fields.filter(f=>f.name in ext).map(f=>({name:f.name,label:f.label||f.name,value:ext[f.name]}));return[{group:'',fields:fs,isArray:false,arrayItems:[]}]}
  let obj=null;try{const p=JSON.parse(previewResult.value.raw_response||'');if(typeof p==='object'&&p!==null)obj=p}catch(e){}
  if(obj)return buildGroups(obj);const keys=Object.keys(ext)
  return[{group:'',fields:keys.map(k=>({name:k,label:snakeLabel(k),value:ext[k]})),isArray:false,arrayItems:[]}]
})
const highlightedSource=computed(()=>{
  if(!previewResult.value)return'';const src=previewResult.value.source_content||'';if(!src)return''
  const vals=[];previewFieldDefs.value.forEach(g=>{
    function collect(fs){fs.forEach(f=>{if(f.value&&f.value!=='-'&&f.value.length>1)vals.push(f.value)})}
    if(g.fields)collect(g.fields);if(g.arrayItems)g.arrayItems.forEach(a=>collect(a.fields))
  });const uniq={};vals.forEach(v=>{const s=String(v);if(s.length>1)uniq[s]=true})
  let result=src.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
  Object.keys(uniq).sort((a,b)=>b.length-a.length).forEach(v=>{const re=new RegExp(v.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi');result=result.replace(re,m=>'<mark class="src-extracted">'+m+'</mark>')});return result
})
// 🔴 兜底那一支今天是**死的**（highlightedSource 对任何非空 source_content 都返回非空的转义串），
//    但仍然必须转义：它拿的是**用户上传的原文**，谁给 highlightedSource 加一个 early return，
//    兜底立刻变成拿原文喂 v-html 的活口子。成本一行，不留这个"一次编辑之外"的坑。
const showHighlightedSource=computed(()=>highlightedSource.value||(previewResult.value?escHtml(previewResult.value.source_content||''):''))

async function load(){
  loading.value=true
  try{const r=await app.api('/api/v1/review/records?limit=9999');records.value=((await r.json()).records||[]).map(r=>({...r,locked_by:''}))}catch(e){}
  try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}
  try{const ar=await app.api('/api/v1/review/auditors');reviewAuditors.value=(await ar.json()).auditors||[]}catch(e){}
  checkOrphans()
  loading.value=false
}
async function checkOrphans(){const ids=[...new Set(records.value.map(r=>r.task_id).filter(Boolean))];for(const tid of ids){const cur=taskNames.value[tid];if(cur&&cur!==tid.slice(0,8)&&cur!=='[已删除]')continue;try{const t=await(await app.api('/api/v1/extraction/tasks/'+tid,{_silent:true})).json();taskNames.value[tid]=t.name||tid.slice(0,8)}catch(e){taskNames.value[tid]='[已删除]'}}}

async function select(r){selected.value=r;previewResult.value=null;detailTask.value=null;sourceHighlight.value='';_matchPositions.value=[];_matchIndex.value=-1
  try{detailTask.value=await(await app.api('/api/v1/extraction/tasks/'+r.task_id)).json()}catch(e){}
  try{const j=await(await app.api('/api/v1/extraction/tasks/'+r.task_id+'/results?limit=9999')).json();previewResult.value=(j.results||[]).find(x=>x.id===r.result_id)||null;formatJsonOutput(previewResult.value)}catch(e){}
}
function isLockedByOther(r){return r.locked_by&&r.locked_by!==deskMyName}

/* 🔴 这里失败**绝不能往下走 `next()`** —— 那会把界面推到下一条，用户以为这条已经通过了。
   失败就停在原地弹一句，让他重试（这正是审核台最怕的静默失败）。 */
async function approve(){if(!selected.value)return;try{await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'approve'}});next()}catch(e){app.t(e.message||'通过失败','error')}}
function rejectOpen(){rejectReason.value='';rejectShow.value=true;setTimeout(()=>{const ta=document.getElementById('rejectTextarea')||document.querySelector('.modal-box textarea');if(ta)ta.focus()},100)}
async function rejectConfirm(){const r=(rejectReason.value||'').trim();if(!r){app.t('请填写驳回原因，便于复核溯源','warning');return}try{if(selected.value)await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'reject',reject_reason:r}});rejectShow.value=false;rejectReason.value='';next()}catch(e){app.t(e.message||'驳回失败','error')}}  // 失败不关弹窗、不 next：原因还留着，可直接重试
/* 批量逐条成败：部分失败必须说出来（审核是逐条记账的，静默少审几条后果很实）。 */
async function batchRejectConfirm(){const r=(rejectReason.value||'').trim();if(!r){app.t('请填写批量驳回原因','warning');return}let ok=0,fail=0,first='';for(const id of selectedIds.value){try{await app.api('/api/v1/review/records/'+id,{method:'PUT',body:{action:'reject',reject_reason:r}});ok++}catch(e){fail++;if(!first)first=e.message||'驳回失败'}};selectedIds.value=[];rejectReason.value='';batchRejectOpen.value=false;load();if(fail)app.t(`驳回 ${ok} 条，${fail} 条失败（${first}）`,ok?'warning':'error')}
async function batchApprove(){let ok=0,fail=0,first='';for(const id of selectedIds.value){try{await app.api('/api/v1/review/records/'+id,{method:'PUT',body:{action:'approve'}});ok++}catch(e){fail++;if(!first)first=e.message||'通过失败'}};selectedIds.value=[];load();if(fail)app.t(`通过 ${ok} 条，${fail} 条失败（${first}）`,ok?'warning':'error')}
async function undo(){if(!selected.value||selected.value.status==='pending')return;try{await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'undo'}});selected.value.status='pending';load()}catch(e){app.t(e.message||'撤销失败','error')}}
function skip(){selected.value=null;load()}
function next(){const l=filteredRecords.value;if(!selected.value||!l.length){load();return};const i=l.findIndex(r=>r.id===selected.value.id);if(i>=0&&i<l.length-1)select(l[i+1]);else selected.value=null;load()}

function toggleChild(rid){const i=selectedIds.value.indexOf(rid);if(i>=0)selectedIds.value.splice(i,1);else selectedIds.value.push(rid)}
function toggleTask(g){const cids=g.children.map(c=>c.id);const all=g.children.every(c=>selectedIds.value.includes(c.id));if(all)selectedIds.value=selectedIds.value.filter(id=>!cids.includes(id));else cids.forEach(id=>{if(!selectedIds.value.includes(id))selectedIds.value.push(id)})}
function taskChecked(g){return g.children.length>0&&g.children.every(c=>selectedIds.value.includes(c.id))}
function taskPartial(g){return g.children.some(c=>selectedIds.value.includes(c.id))&&!taskChecked(g)}
function taskName(tid){if(!tid)return'?';if(!taskNames.value[tid]){taskNames.value[tid]=tid.slice(0,8);app.api('/api/v1/extraction/tasks/'+tid,{_silent:true}).then(r=>{if(r.ok)return r.json()}).then(t=>{if(t&&t.name)taskNames.value[tid]=t.name;else taskNames.value[tid]='[已删除]'}).catch(()=>{taskNames.value[tid]='[已删除]'})}return taskNames.value[tid]||tid.slice(0,8)}
function docName(c){return c.source_ref||('#'+(c.result_id||'').slice(0,8))}
function cfgName(tid){const c=configs.value.find(x=>x.id===tid);return c?c.name:'—'}
function stLabel(st){const m={pending:'待审核',approved:'已通过',rejected:'已驳回',corrected:'已修正',auto_passed:'自动通过'};return m[st]||st}
function stBg(st){const m={pending:'#f3f4f6',approved:'#ecfdf5',rejected:'#fef2f2',corrected:'#ecfdf5'};return m[st]||'#f3f4f6'}
function stFg(st){const m={pending:'#374151',approved:'#059669',rejected:'#dc2626',corrected:'#059669'};return m[st]||'#374151'}
function badgeInfo(ruleId){const r=ruleId||'';if(r==='sensitive')return{label:'PIPL敏感',bg:'#fef2f2',fg:'#dc2626',border:'#fecaca'};if(r==='sample')return{label:'抽样',bg:'#f5f3ff',fg:'#7c3aed',border:'#ddd6fe'};return{label:'规则',bg:'#eff6ff',fg:'#2563eb',border:'#bfdbfe'}}
const interceptBanner=computed(()=>{
  if(!previewResult.value)return null
  const reason=previewResult.value.review_reason||''
  const err=previewResult.value.error||''
  if(reason.includes('敏感'))return{type:'sensitive',title:'PIPL 敏感字段拦截',text:reason||err}
  if(reason.startsWith('抽样人工确认')||reason.startsWith('全量人工确认'))return{type:'sample',title:reason,text:err}
  return null
})
function relTime(ts){if(!ts)return'';const d=new Date(ts);if(isNaN(d.getTime()))return ts?.slice(0,10);const diff=Date.now()-d,m=Math.floor(diff/60000);if(m<60)return m<=1?'刚刚':m+'分钟前';if(m<1440)return Math.floor(m/60)+'小时前';return Math.floor(m/1440)+'天前'}
function toggleExpand(tid){expanded[tid]=!expanded[tid]}
function expandAll(){tree.value.forEach(g=>expanded[g.task.id]=true)}
function collapseAll(){tree.value.forEach(g=>expanded[g.task.id]=false)}

// Context menu
function ctxTask(e,g){ctx.show=true;ctx.renaming=false;ctx.x=e.clientX;ctx.y=e.clientY;ctx.isTask=true;ctx.taskGroup=g}
function ctxDoc(e,c){ctx.show=true;ctx.x=e.clientX;ctx.y=e.clientY;ctx.isTask=false;ctx.item=c}
/* 关菜单时一并复位重命名态 —— 否则下次右键打开的就是上次残留的那个输入框。 */
function ctxClose(){ctx.show=false;ctx.renaming=false;ctxRenameVal=''}
/* 🔴 原来是**既不 await 也不 catch** 的放飞请求：保存失败连 unhandled rejection 都算不上（没人接），
   用户看到列表刷新后名字没变、也没有任何解释。 */
/* 重命名：原来用原生 `prompt()`，现在是右键菜单里的**就地输入**（两段式：
   首击把菜单项换成 input 并聚焦，回车提交）。`ctxRenameSubmit` 保留原先的
   `app.api` + `catch → app.t` 形状（失败必须说出来，且**不关菜单**，用户还能再试）。 */
function ctxRenameStart(){const g=ctx.taskGroup;ctxRenameVal=(g&&g.task&&g.task.name)||'';ctx.renaming=true;nextTick(()=>{const el=ctxRenameInput.value;if(el){el.focus();el.select()}})}
async function ctxRenameSubmit(){const g=ctx.taskGroup;const nm=(ctxRenameVal||'').trim();if(!nm)return;if(nm===g.task.name){ctxClose();return}try{await app.api('/api/v1/extraction/tasks/'+g.task.id,{method:'PUT',body:{name:nm}});ctxClose();load()}catch(e){app.t(e.message||'重命名失败','error')}}
/* 导出失败必须弹：拿不到文件时浏览器**毫无反应**，静默 = 「点了没用」。 */
async function ctxExport(){const g=ctx.taskGroup;try{const r=await app.api('/api/v1/extraction/tasks/'+g.task.id+'/export',{method:'POST',body:{format:'csv'}});const b=await r.blob();const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=g.task.id+'.csv';a.click()}catch(e){app.t(e.message||'导出失败','error')}finally{ctxClose()}}

// Transfer（后端是 PUT action=transfer + to_auditor 单审核人，前端改单选）
function transferToggle(u){transferIds.value=[u]}
async function transferConfirm(){const to=transferIds.value[0];if(!to||!selected.value){app.t('请选择审核员','warning');return}try{await app.api('/api/v1/review/records/'+selected.value.id,{method:'PUT',body:{action:'transfer',to_auditor:to}})}catch(e){app.t('转派失败: '+(e.message||''),'error')}transferShow.value=false;transferIds.value=[];load()}  // 成功后不弹：列表刷新后审核员列就是结果

// Preview editing
function formatJsonOutput(r){const raw=(r&&r.raw_response)||(previewResult.value&&previewResult.value.raw_response)||'';try{const obj=JSON.parse(raw);formattedJson.value=syntaxHighlight(JSON.stringify(obj,null,2))}catch(e){formattedJson.value=escHtml(raw)||'<span style="color:#676e95">// 无模型输出</span>'}}
// syntaxHighlight / escHtml 已搬到 lib/render.js —— 这两个函数原先在本文件与
// TasksView.vue 里各有一份逐字相同的副本（bug 也逐字相同）。别再往这里抄回来。
function highlightInSource(val){if(!val||!previewResult.value)return;const text=previewResult.value.source_content||'';if(val!==_lastSearchTerm.value){_matchPositions.value=[];_matchIndex.value=-1;_lastSearchTerm.value=val;activeSearchVal.value=val;const re=new RegExp(val.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'gi');let m;while((m=re.exec(text))!==null)_matchPositions.value.push({idx:m.index,len:m[0].length})}if(_matchPositions.value.length===0){sourceHighlight.value='';return}_matchIndex.value=(_matchIndex.value+1)%_matchPositions.value.length;const cur=_matchPositions.value[_matchIndex.value];sourceHighlight.value=text.slice(0,cur.idx).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')+'<mark style="background:var(--c-mark-bg);border-radius:2px;padding:1px 2px;">'+text.slice(cur.idx,cur.idx+cur.len).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')+'</mark>'+text.slice(cur.idx+cur.len).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');nextTick(()=>{const el=document.querySelector('.col-original mark');if(el)el.scrollIntoView({behavior:'smooth',block:'center'})})}
async function saveResultEdit(){const p=previewResult.value;if(!p||!selected.value)return;if(!isMarkdownMode.value)syncJsonFromExtracted();else formattedJson.value=escHtml(p.raw_response||'');try{await app.api('/api/v1/extraction/tasks/'+selected.value.task_id+'/results/'+p.id,{method:'POST',body:{extracted:p.extracted,raw_response:p.raw_response,status:'success',saved_to_db:false}});p.status='success';previewEdit.value=false}catch(e){app.t(e.message||'保存修正失败','error')}}  // 失败不退出编辑态：改了一半的内容还在
function syncJsonFromExtracted(){if(!previewResult.value)return;const ext=previewResult.value.extracted||{};const raw=previewResult.value.raw_response||'';try{const obj=JSON.parse(raw);if(!obj||typeof obj!=='object')return;deepMerge(obj,ext);previewResult.value.raw_response=JSON.stringify(obj);formattedJson.value=syntaxHighlight(JSON.stringify(obj,null,2))}catch(e){}}
function deepMerge(target,ext){if(!target||typeof target!=='object')return;Object.keys(target).forEach(k=>{const v=target[k];if(v&&typeof v==='object'&&!Array.isArray(v))deepMerge(v,ext);else if(Array.isArray(v))v.forEach(it=>deepMerge(it,ext));else{if(ext[k]!==undefined)target[k]=ext[k]}})}
function copyJsonOutput(){const raw=previewResult.value&&previewResult.value.raw_response||'';if(!raw){app.t('无内容可复制','warning');return}try{navigator.clipboard.writeText(JSON.stringify(JSON.parse(raw),null,2))}catch(e){navigator.clipboard.writeText(raw)}app.t('已复制','success')}
function fmtVal(v){if(v===null||v===undefined)return'-';if(typeof v==='string')return v;return String(v)}
function snakeLabel(k){return String(k).replace(/_/g,' ')}
function buildGroups(obj){if(!obj||typeof obj!=='object')return[];const groups=[];Object.keys(obj).forEach(tk=>{const v=obj[tk];if(v&&typeof v==='object'&&!Array.isArray(v)){Object.keys(v).forEach(sk=>{const sv=v[sk],g={group:sk,fields:[],isArray:false,arrayItems:[]};if(Array.isArray(sv)){g.isArray=true;g.arrayItems=sv.map((it,idx)=>({idx:idx+1,fields:objFields(it)}))}else if(sv&&typeof sv==='object')g.fields=objFields(sv);else g.fields=[{name:sk,label:snakeLabel(sk),value:fmtVal(sv)}];groups.push(g)})}else if(Array.isArray(v)){groups.push({group:tk,isArray:true,fields:[],arrayItems:v.map((it,idx)=>({idx:idx+1,fields:objFields(it)}))})}else{groups.push({group:tk,fields:[{name:tk,label:snakeLabel(tk),value:fmtVal(v)}],isArray:false,arrayItems:[]})}});return groups}
function objFields(it){if(!it||typeof it!=='object')return[{name:'value',label:'value',value:fmtVal(it)}];return Object.keys(it).map(fk=>({name:fk,label:snakeLabel(fk),value:fmtVal(it[fk])}))}

// Column resize
function startColResize(e,which){
  e.preventDefault()
  const sX=e.clientX
  if(which==='left'){
    const leftPanel=e.target.parentElement.querySelector('[style*="flex:0 0 300px"]')||e.target.parentElement.firstChild
    const rightArea=e.target.nextElementSibling
    const lW=leftPanel.offsetWidth,rW=rightArea.offsetWidth
    function move(ev){
      const dx=ev.clientX-sX
      leftPanel.style.flex='0 0 '+Math.max(150,Math.min(500,lW+dx))+'px'
      leftPanel.style.minWidth=Math.max(150,lW+dx)+'px'
    }
    function up(){document.removeEventListener('mousemove',move);document.removeEventListener('mouseup',up)}
    document.addEventListener('mousemove',move);document.addEventListener('mouseup',up)
  }else{
    const container=e.target.parentElement
    const cols=container.querySelectorAll('.col-original,.col-fields,.col-json')
    const origWidths=Array.from(cols).map(c=>c.offsetWidth)
    const idx=which==='mid1'?0:1
    function move(ev){
      const dx=ev.clientX-sX
      const w0=Math.max(100,origWidths[idx]+dx)
      const w1=Math.max(100,origWidths[idx+1]-dx)
      cols[idx].style.flex='0 0 '+w0+'px'
      cols[idx+1].style.flex='0 0 '+w1+'px'
    }
    function up(){document.removeEventListener('mousemove',move);document.removeEventListener('mouseup',up)}
    document.addEventListener('mousemove',move);document.addEventListener('mouseup',up)
  }
}

// Keyboard
function onKey(e){if(app.activeTab!=='review-desk')return;if(e.target.tagName==='INPUT'||e.target.tagName==='TEXTAREA')return;if(!selected.value){if(e.key==='ArrowDown'){e.preventDefault();const docs=filteredRecords.value;if(docs.length)select(docs[0])}return}
  switch(e.key){case'Enter':e.preventDefault();approve();break;case'r':case'R':e.preventDefault();rejectOpen();break;case't':case'T':e.preventDefault();transferShow.value=!transferShow.value;break;case'n':case'N':e.preventDefault();skip();break;case'ArrowDown':e.preventDefault();next();break;case'ArrowUp':e.preventDefault();const docs=filteredRecords.value;const i=docs.findIndex(r=>r.id===selected.value.id);if(i>0)select(docs[i-1]);break}}
onMounted(()=>{load();document.addEventListener('keydown',onKey)})
onUnmounted(()=>document.removeEventListener('keydown',onKey))
</script>
