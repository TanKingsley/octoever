<template>
  <div class="main-header"><div><h2>数据流编排</h2><p>创建和管理 DAG 提取流水线模板</p></div>
    <div style="display:flex;gap:8px;"><button class="btn btn-primary" @click="pickImport"><span v-html="app.icons.download" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>导入</button><button class="btn btn-primary" @click="openEditor(null)">＋ 新建编排</button></div>
    <input type="file" ref="importInput" accept=".json" @change="doImport" style="display:none;">
  </div>
  <div class="main-body">
    <div v-if="flows.length>0" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,360px));gap:16px;">
      <div v-for="(f,i) in flows" :key="f.id" style="display:flex;flex-direction:column;gap:6px;">
        <div style="min-height:200px;display:flex;flex-direction:column;cursor:pointer;position:relative;padding:8px 18px 4px 18px;background:var(--c-surface);border:1px solid var(--c-border);border-radius:12px;box-shadow:0 1px 3px rgba(0,0,0,.04);" @click="cardClick(f)">
          <div style="position:absolute;top:8px;right:10px;display:flex;gap:6px;z-index:5;">
            <div :class="['act-btn','del',{'arm-on':armed==='row'+f.id}]" @click.stop="delToggle(f)" :title="armed==='row'+f.id?'再点一次确认删除':'删除'"><span v-if="armed==='row'+f.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></div>
            <div class="act-btn copy" @click.stop="copyFlow(f)" title="复制" v-html="app.icons.copy" style="width:24px;height:24px;"></div>
            <div class="act-btn export" @click.stop="exportFlow(f)" title="导出" v-html="app.icons.download" style="width:24px;height:24px;"></div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:14px;padding-right:70px;">
            <span v-html="app.icons.link" style="width:16px;height:16px;display:inline-flex;color:#7c3aed;flex-shrink:0;"></span>
            <div v-if="renameId!==f.id" @click.stop="renameId=f.id;renameVal=f.name" style="font-weight:700;font-size:16px;cursor:text;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;width:83%;flex-shrink:0;" title="单击编辑名称">{{f.name||'未命名'}}</div>
            <input v-else ref="renameInput" v-model="renameVal" @blur="doRename(f)" @keydown.enter="doRename(f)" @keydown.escape="renameId=''" @click.stop style="width:83%;flex-shrink:0;font-weight:700;font-size:16px;border:none;border-bottom:2px solid var(--c-accent);outline:none;padding:0;background:transparent;">
          </div>
          <div style="flex:1;display:flex;align-items:center;justify-content:center;margin:0 0 4px 0;">
          <svg v-if="(f.config?.dag_nodes||[]).length>0" width="100%" height="80" style="overflow:visible;">
            <line v-for="(e,ei) in (f.config?.dag_edges||[])" :key="'l'+ei" :x1="miniPos(f,e.from).x" :y1="miniPos(f,e.from).y" :x2="miniPos(f,e.to).x" :y2="miniPos(f,e.to).y" stroke="#d1d5db" stroke-width="1.5"/>
            <g v-for="(n,ni) in (f.config?.dag_nodes||[]).slice(0,10)" :key="'n'+ni">
              <circle :cx="miniPos(f,n.id).x" :cy="miniPos(f,n.id).y" r="10" :fill="dagNodeColor(n.type)" opacity=".85"/>
              <text :x="miniPos(f,n.id).x" :y="miniPos(f,n.id).y+3" text-anchor="middle" font-size="8" fill="#fff" font-weight="600">{{nodeIcon(n.type)}}</text>
            </g>
          </svg>
          <span v-else style="font-size:11px;color:var(--c-text-muted);">空白编排</span>
          </div>
          <div style="font-size:10px;color:var(--c-text-muted);display:flex;align-items:center;justify-content:space-between;border-top:1px solid var(--c-border-light);padding-top:4px;">
            <span>{{(f.config?.dag_nodes||[]).length}} 节点 · {{(f.config?.dag_edges||[]).length}} 连线</span>
            <span @click.stop="aiSummary(f)" class="act-btn ai" style="width:24px;height:24px;background:rgba(124,58,237,.08);color:#7c3aed;cursor:pointer;" :title="f._aiLoading?'分析中...':'AI 分析'"><span v-if="f._aiLoading" class="spinner"></span><span v-else v-html="app.icons.robot||'🤖'" style="width:14px;height:14px;display:inline-flex;align-items:center;justify-content:center;"></span></span>
          </div>
        </div>
        <div v-if="f._aiSummary" class="ai-card" :style="{background:['#fef2f2','#fff7ed','#fefce8','#f0fdf4','#eff6ff','#f5f3ff','#fdf2f8'][i%7]}">
          <div style="display:flex;justify-content:space-between;margin-bottom:4px;"><span style="font-weight:700;font-size:11px;">🤖 分析</span><span @click="f._aiSummary=''" style="cursor:pointer;"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></span></div>
          <div style="white-space:pre-wrap;font-size:11px;line-height:1.7;">{{f._aiSummary}}</div>
        </div>
      </div>
    </div>
    <div v-else style="flex:1;display:flex;align-items:center;justify-content:center;"><OctoDagEmpty @select="openEditor(null)" /></div>
  </div>

  <!-- ═══════════ DAG 编辑抽屉 ═══════════ -->
  <div v-if="dagFlowEdit" style="position:fixed;inset:0;z-index:1000;display:flex;">
    <div @click="dagFlowEdit=null" style="position:absolute;inset:0;background:rgba(15,23,42,.2);backdrop-filter:blur(2px);"></div>
    <div @mouseleave="dagAutoSave()" style="position:absolute;right:0;top:0;bottom:0;width:min(1080px,100vw);background:var(--c-surface);box-shadow:-8px 0 32px rgba(0,0,0,.12);display:flex;flex-direction:column;animation:dragIn .25s ease-out;">
      <div style="display:flex;align-items:center;justify-content:space-between;padding:18px 24px;border-bottom:1px solid var(--c-border-light);flex-shrink:0;">
        <h3 style="font-size:15px;font-weight:700;margin:0;">{{dagFlowEdit.id?'编辑':'新建'}}编排</h3>
        <button class="btn btn-ghost btn-sm" @click="dagFlowEdit=null" style="font-size:16px;width:32px;height:32px;padding:0;">✕</button>
      </div>
      <div style="flex:1;overflow-y:auto;padding:20px 24px;display:flex;flex-direction:column;gap:10px;">
        <div style="border:1px solid var(--c-border);border-radius:10px;padding:10px 16px;background:var(--c-surface);display:flex;align-items:center;gap:10px;flex-shrink:0;flex-wrap:wrap;">
          <span style="font-size:12px;font-weight:700;white-space:nowrap;display:flex;align-items:center;gap:4px;"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><polyline points="10 9 9 9 8 9"/></svg>编排名称 <span style="color:var(--c-danger);">*</span></span>
          <div style="flex:1;display:flex;flex-direction:column;gap:4px;">
            <input class="form-input" v-model="dagFlowEdit.name" :class="dagFlowNameErr?'pulse-error':''" @input="dagFlowNameErr=''" style="font-size:13px;" placeholder="例：多模型投票提取">
            <div v-if="dagFlowNameErr" style="font-size:11px;color:#ef4444;">⚠️ 请输入编排名称</div>
          </div>
        </div>
        <div style="border:1px solid var(--c-border);border-radius:12px;padding:12px;background:var(--c-surface);flex:1;display:flex;flex-direction:column;min-height:0;">
          <div :style="dagExpanded?{position:'fixed',inset:'0',zIndex:10000,background:'rgba(15,23,42,.6)',backdropFilter:'blur(4px)',padding:'24px',display:'flex',alignItems:'center',justifyContent:'center'}:{flex:1,display:'flex',flexDirection:'column',minHeight:0}">
          <div :style="{...dagExpanded?{width:'100%',height:'100%',maxWidth:'1400px',maxHeight:'900px',borderRadius:'12px',boxShadow:'0 24px 80px rgba(0,0,0,.25)'}:{flex:1},border:'1px solid var(--c-border)',borderRadius:'10px',overflow:'hidden',position:'relative',background:'#f8fafc',cursor:dagEdgeDragging?'crosshair':dagPanning?'grabbing':dagDragging>=0?'grabbing':dagSpaceHeld?'grab':'default'}"
               ref="dagCanvasRef"
               @touchstart="dagTouchStart" @touchmove="dagTouchMove" @touchend="dagTouchEnd" @touchcancel="dagTouchEnd"
               @mousemove="dagMouseMove" @mouseup="dagMouseUp" @mouseleave="dagMouseUp"
               @wheel.prevent="dagWheel" @contextmenu.prevent="dagContextStart"
               @mousedown="dagCanvasMouseDown($event)" @click="dagCanvasClick" @dragover.prevent @drop="dagCanvasDrop($event)">
            <div v-if="(dagFlowEdit.config.dag_nodes||[]).length===0" style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;pointer-events:none;z-index:1;"><div style="text-align:center;color:var(--c-text-muted);"><div style="font-size:32px;margin-bottom:8px;">⚡</div><div style="font-size:12px;font-weight:600;">从左侧面板点击节点添加到画布</div></div></div>
            <div v-if="(dagFlowEdit.config.dag_nodes||[]).length>0" style="position:absolute;bottom:8px;left:8px;z-index:20;font-size:10px;color:var(--c-text-muted);background:rgba(255,255,255,.8);padding:2px 6px;border-radius:4px;">{{Math.round((dagZoom||1)*100)}}%</div>
            <!-- 右键菜单 -->
            <div v-if="dagCtxMenu.show" @click.stop="dagCtxMenu.show=false" @mouseleave="dagCtxMenu.show=false" :style="{position:'absolute',left:dagCtxMenu.x+'px',top:dagCtxMenu.y+'px',zIndex:100,background:'#fff',border:'1px solid var(--c-border)',borderRadius:'8px',padding:'4px',boxShadow:'0 4px 16px rgba(0,0,0,.12)',minWidth:'130px'}">
              <div @click.stop="dagCopyNode();dagCtxMenu.show=false" style="padding:5px 10px;font-size:11px;cursor:pointer;border-radius:4px;">⧉ 复制节点</div>
              <div @click.stop="dagDeleteToggle(dagSelected);dagCtxMenu.show=false" style="padding:5px 10px;font-size:11px;cursor:pointer;border-radius:4px;color:#ef4444;">✕ 删除节点</div>
              <div @click.stop="dagClearEdges(dagSelected);dagCtxMenu.show=false" style="padding:5px 10px;font-size:11px;cursor:pointer;border-radius:4px;">🔗 清空连线</div>
              <div style="height:1px;background:var(--c-border);margin:2px 0;"></div>
              <div @click.stop="dagFitView();dagCtxMenu.show=false" style="padding:5px 10px;font-size:11px;cursor:pointer;border-radius:4px;">⊞ 适配视图</div>
            </div>
            <!-- 帮助弹窗 -->
            <div v-if="dagShowHelp" @click.stop style="position:absolute;bottom:40px;right:8px;z-index:50;width:340px;max-height:420px;overflow-y:auto;background:var(--c-surface);border:1px solid var(--c-border);border-radius:12px;box-shadow:0 12px 40px rgba(0,0,0,.15);font-size:10px;line-height:1.5;">
              <div style="display:flex;justify-content:space-between;align-items:center;padding:12px 14px;border-bottom:1px solid var(--c-border-light);position:sticky;top:0;background:var(--c-surface);z-index:1;border-radius:12px 12px 0 0;">
                <span style="font-weight:700;font-size:13px;">📖 节点参考</span>
                <span @click="dagShowHelp=false" style="cursor:pointer;font-size:14px;color:var(--c-text-muted);line-height:1;">✕</span>
              </div>
              <div style="padding:10px 14px;">
                <div style="font-weight:700;font-size:11px;margin-bottom:6px;color:var(--c-text);">节点类型</div>
                <div v-for="t in dagHelpNodes" :key="t.type" style="margin-bottom:10px;padding-bottom:10px;border-bottom:1px solid var(--c-border-light);">
                  <div style="display:flex;align-items:center;gap:6px;margin-bottom:3px;">
                    <span :style="{color:dagNodeColor(t.type),fontWeight:'700',fontSize:'12px'}">{{nodeIcon(t.type)}}</span>
                    <span style="font-weight:700;font-size:11px;">{{dagNodeLabel(t)}}</span>
                  </div>
                  <div style="color:var(--c-text-muted);font-size:10px;line-height:1.5;">{{t.desc}}</div>
                </div>
              </div>
              <div style="padding:0 14px 10px;">
                <div style="font-weight:700;font-size:11px;margin-bottom:6px;padding-top:8px;border-top:1px solid var(--c-border);">⌨️ 快捷键</div>
                <div v-for="s in dagShortcuts" :key="s.key" style="display:flex;gap:8px;align-items:flex-start;margin-bottom:5px;font-size:10px;">
                  <code style="background:var(--c-code-bg);padding:2px 6px;border-radius:3px;white-space:nowrap;flex-shrink:0;font-size:9px;min-width:80px;text-align:center;">{{s.key}}</code>
                  <span style="color:var(--c-text-muted);line-height:1.6;">{{s.desc}}</span>
                </div>
              </div>
            </div>
            <!-- 画布按钮 -->
            <div style="position:absolute;top:8px;right:8px;z-index:20;display:flex;gap:4px;">
              <div @click.stop="dagZoomBy(-0.2)" title="缩小" style="width:26px;height:26px;border-radius:6px;background:rgba(255,255,255,.9);border:1px solid var(--c-border);display:flex;align-items:center;justify-content:center;cursor:pointer;font-size:15px;color:var(--c-text-secondary);">−</div>
              <div @click.stop="dagZoomBy(0.2)" title="放大" style="width:26px;height:26px;border-radius:6px;background:rgba(255,255,255,.9);border:1px solid var(--c-border);display:flex;align-items:center;justify-content:center;cursor:pointer;font-size:15px;color:var(--c-text-secondary);">＋</div>
              <div @click.stop="dagFitView()" title="适配视图" style="width:26px;height:26px;border-radius:6px;background:rgba(255,255,255,.9);border:1px solid var(--c-border);display:flex;align-items:center;justify-content:center;cursor:pointer;font-size:13px;"><span style="display:inline-block;width:12px;height:12px;border-radius:50%;border:2px solid #6b7280;position:relative;"><span style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);width:3px;height:3px;border-radius:50%;background:#6b7280;"></span></span></div>
              <div @click.stop="dagExpanded=!dagExpanded;if(dagExpanded)dagResetView()" :title="dagExpanded?'收起':'全屏'" style="width:26px;height:26px;border-radius:6px;background:rgba(255,255,255,.9);border:1px solid var(--c-border);display:flex;align-items:center;justify-content:center;cursor:pointer;font-size:13px;">{{dagExpanded?'┅':'⛶'}}</div>
            </div>
            <div style="position:absolute;bottom:8px;right:8px;z-index:20;display:flex;gap:6px;">
              <div @click.stop="dagShowHelp=!dagShowHelp" title="帮助" style="width:26px;height:26px;border-radius:50%;background:rgba(255,255,255,.9);border:1px solid var(--c-border);display:flex;align-items:center;justify-content:center;cursor:pointer;font-size:13px;color:var(--c-text-secondary);">?</div>
            </div>
            <!-- 节点面板 -->
            <div style="position:absolute;top:8px;left:8px;z-index:20;display:flex;flex-direction:column;gap:3px;max-height:calc(100%-40px);overflow-y:auto;">
              <div v-for="g in dagNodeGroups" :key="g.label" style="background:rgba(255,255,255,.94);border:1px solid var(--c-border);border-radius:8px;overflow:hidden;box-shadow:0 1px 4px rgba(0,0,0,.06);">
                <div @click="g.open=!g.open" style="padding:5px 10px;font-size:12px;font-weight:700;color:var(--c-text-muted);cursor:pointer;user-select:none;">{{g.label}} {{g.open?'▾':'▸'}}</div>
                <div v-show="g.open" style="display:flex;flex-direction:column;gap:2px;padding:3px 6px 6px;"><div v-for="t in g.items" :key="t.type" draggable="true" @dragstart="dagDragType=t.type" @dragend="dagDragType=null" @click.stop="addDagNode(t.type)" :title="dagNodeTooltip(t)" style="display:flex;align-items:center;gap:6px;padding:4px 8px;border-radius:6px;cursor:grab;font-size:13px;color:var(--c-text);white-space:nowrap;"><span :style="{color:dagNodeColor(t.type),fontSize:'16px'}">{{nodeIcon(t)}}</span>{{t.name}}</div></div>
              </div>
            </div>
            <!-- 缩放层 -->
            <div :style="{transform:'scale('+(dagZoom||1)+') translate('+(dagPanX||0)+'px,'+(dagPanY||0)+'px)',transformOrigin:'0 0',position:'absolute',inset:0}">
              <svg width="100%" height="100%" style="position:absolute;inset:0;pointer-events:none;z-index:0;"><defs><pattern id="dagGrid4" width="16" height="16" patternUnits="userSpaceOnUse"><circle cx="8" cy="8" r="0.3" fill="#e2e8f0"/></pattern><marker id="dagArrow4" markerWidth="5" markerHeight="4" refX="4.5" refY="2" orient="auto"><polygon points="0 0,5 2,0 4" fill="#a8b4c4"/></marker></defs><rect width="100%" height="100%" fill="url(#dagGrid4)"/></svg>
              <svg width="100%" height="100%" style="position:absolute;inset:0;z-index:5;">
                <path v-for="(e,ei) in (dagFlowEdit.config.dag_edges||[])" :key="'e'+ei" :d="dagEdgePath(e)" :stroke="dagHoveredEdge===ei?'#ef4444':e.port==='true'?'#10b981':e.port==='false'?'#f59e0b':'#a8b4c4'" :stroke-width="dagHoveredEdge===ei?3:2.5" fill="none" marker-end="url(#dagArrow4)" style="pointer-events:stroke;cursor:pointer;transition:stroke .15s;" @mouseenter="edgeHoverIn(ei)" @mouseleave="edgeHoverOut()"/>
                <template v-for="(e,ei) in (dagFlowEdit.config.dag_edges||[])" :key="'l'+ei">
                  <text v-if="e.port==='true'||e.port==='false'" :x="dagEdgeMidpoint(e).x" :y="dagEdgeMidpoint(e).y-8" text-anchor="middle" font-size="9" :fill="e.port==='true'?'#10b981':'#f59e0b'" font-weight="600" style="pointer-events:none;">{{e.port==='true'?'满足阈值':'不满足阈值'}}</text>
                </template>
                <g v-if="dagHoveredEdge>=0&&(dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]" @mouseenter="edgeDelHoverIn()" @mouseleave="edgeDelHoverOut()" @click.stop="edgeDelClick()" style="cursor:pointer;">
                  <circle :cx="dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).x" :cy="dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).y" r="7" fill="#fef2f2" stroke="#fca5a5" stroke-width="1.5"/>
                  <path :d="'M'+(dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).x-2)+','+(dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).y-3.5)+' L'+(dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).x+2)+','+(dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).y+3.5)+' M'+(dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).x-2)+','+(dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).y+3.5)+' L'+(dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).x+2)+','+(dagEdgeMidpoint((dagFlowEdit.config.dag_edges||[])[dagHoveredEdge]).y-3.5)" stroke="#ef4444" stroke-width="1.5" stroke-linecap="round" fill="none"/>
                </g>
              </svg>
              <svg v-if="dagEdgeDragging" width="100%" height="100%" style="position:absolute;inset:0;pointer-events:none;z-index:8;"><path :d="dagTempEdgePath()" stroke="#3b82f6" stroke-width="2" stroke-dasharray="6 3" fill="none"/></svg>
              <div v-for="(n,i) in (dagFlowEdit.config.dag_nodes||[])" :key="'n'+i"
                   @mousedown.stop="dagCfgNodeIdx===i||dagNodeDown(i,$event)"
                   @click.stop="dagCfgNodeIdx===i||dagNodeClick(i,$event)"
                   @dblclick.stop="dagCfgOpen(i,$event)"
                   @contextmenu.stop="dagNodeCtxMenu(i,$event)"
                   @mouseenter="dagPortHover=i" @mouseleave="dagPortHover=-1"
                   :style="{position:'absolute',left:(n.x-(n.type==='condition'?45:55))+'px',top:(n.y-(n.type==='condition'?40:18))+'px',width:n.type==='condition'?'90px':'110px',display:'flex',alignItems:'center',justifyContent:'center',zIndex:dagCfgNodeIdx===i?20:10,cursor:dagCfgNodeIdx===i?'default':'move',userSelect:'none'}">
                <!-- 输入端口 -->
                <div v-if="n.type!=='start'&&dagCfgNodeIdx!==i" @mouseup.stop="dagPortInUp(i,$event)" :style="{position:'absolute',left:'-2.5px',top:'50%',transform:'translateY(-50%)',width:dagPortHover===i||dagEdgeDragging?'10px':'5px',height:dagPortHover===i||dagEdgeDragging?'10px':'5px',borderRadius:'50%',background:dagPortHover===i||dagEdgeDragging?'#3b82f6':'#9ca3af',border:dagPortHover===i||dagEdgeDragging?'2px solid #fff':'2px solid transparent',boxShadow:dagPortHover===i||dagEdgeDragging?'0 0 0 1px #3b82f6':'none',zIndex:3,transition:'all .15s',cursor:'crosshair'}"></div>
                <!-- 节点主体 -->
                <div v-if="dagCfgNodeIdx!==i" :style="{flex:1,minHeight:n.type==='condition'?'80px':'36px',background:'linear-gradient(135deg,'+dagNodeColor(n.type)+','+dagNodeColor(n.type)+'dd)',color:'#fff',borderRadius:n.type==='condition'?'0':'10px',display:'flex',alignItems:'center',justifyContent:'center',fontSize:'11px',fontWeight:'500',letterSpacing:'.3px',padding:n.type==='condition'?'0':'6px 14px',boxShadow:dagSelected===i?'0 0 0 2px rgba(59,130,246,.4),0 6px 20px rgba(0,0,0,.12)':'0 1px 3px rgba(0,0,0,.08)',transition:'box-shadow .2s,transform .15s',transform:dagSelected===i?'scale(1.04)':'scale(1)',clipPath:n.type==='condition'?'polygon(50% 0%,100% 50%,50% 100%,0% 50%)':'none'}"><span :style="{fontSize:n.type==='condition'?'9px':'11px'}">{{nodeIcon(n)}} {{dagNodeLabel(n)}}</span></div>
                <!-- 配置面板 -->
                <div v-if="dagCfgNodeIdx===i" @click.stop :style="{width:'280px',minHeight:'80px',background:'#fff',borderRadius:'12px',display:'flex',flexDirection:'column',fontSize:'12px',boxShadow:'0 8px 32px rgba(0,0,0,.15)',overflow:'hidden'}">
                  <div :style="{display:'flex',justifyContent:'space-between',alignItems:'center',padding:'10px 14px',background:dagNodeColor(n.type),color:'#fff'}">
                    <span style="font-weight:700;font-size:12px;">{{nodeIcon(n)}} {{dagNodeLabel(n)}}</span>
                    <span @click.stop="dagCfgNodeIdx=-1" style="cursor:pointer;font-size:14px;opacity:.7;line-height:1;" title="关闭">✕</span>
                  </div>
                  <div v-if="getNodeConfigFields(n).fields.length===0" style="padding:14px;color:var(--c-text-muted);font-size:11px;">{{getNodeConfigFields(n).note}}</div>
                  <div v-else style="padding:10px 14px;display:flex;flex-direction:column;gap:8px;">
                    <div v-for="f in getNodeConfigFields(n).fields" :key="f.key" style="display:flex;flex-direction:column;gap:2px;">
                      <span style="font-size:10px;color:var(--c-text-muted);font-weight:600;">{{f.label}}</span>
                      <select v-if="f.tag==='select'" v-model="n[f.key]" style="width:100%;padding:5px 8px;border:1px solid var(--c-border);border-radius:6px;font-size:11px;background:var(--c-surface-alt);color:var(--c-text);box-sizing:border-box;">
                        <option v-for="o in f.opts" :value="o.v">{{o.l}}</option>
                      </select>
                      <input v-else v-model="n[f.key]" style="width:100%;padding:5px 8px;border:1px solid var(--c-border);border-radius:6px;font-size:11px;background:var(--c-surface-alt);color:var(--c-text);box-sizing:border-box;" :placeholder="f.ph||''">
                    </div>
                    <div v-if="getNodeConfigFields(n).note" style="font-size:10px;color:var(--c-accent);padding-top:4px;border-top:1px solid var(--c-border-light);">{{getNodeConfigFields(n).note}}</div>
                  </div>
                </div>
                <!-- 选中操作按钮 -->
                <div v-if="dagSelected===i&&dagCfgNodeIdx!==i" style="position:absolute;top:-8px;left:-8px;z-index:20;"><div @click.stop="dagCopyNode()" title="复制" style="width:16px;height:16px;border-radius:50%;background:var(--c-surface);border:1px solid var(--c-border);display:flex;align-items:center;justify-content:center;font-size:8px;cursor:pointer;box-shadow:0 1px 4px rgba(0,0,0,.1);color:var(--c-fg-blue);">⧉</div></div>
                <div v-if="dagSelected===i&&dagCfgNodeIdx!==i" style="position:absolute;top:-8px;left:50%;transform:translateX(-50%);z-index:20;"><div @click.stop="dagCfgOpen(i,$event)" title="配置" style="width:16px;height:16px;border-radius:50%;background:var(--c-surface);border:1px solid var(--c-border);display:flex;align-items:center;justify-content:center;font-size:9px;cursor:pointer;box-shadow:0 1px 4px rgba(0,0,0,.1);color:var(--c-text-secondary);">⚙</div></div>
                <div v-if="dagSelected===i&&dagCfgNodeIdx!==i" style="position:absolute;top:-8px;right:-8px;z-index:20;"><div @click.stop="dagDeleteToggle(i)" title="删除" :style="{width:'16px',height:'16px',borderRadius:'50%',background:dagDeleteConfirmIdx===i?'#ef4444':'#fff',border:dagDeleteConfirmIdx===i?'none':'1px solid var(--c-border)',display:'flex',alignItems:'center',justifyContent:'center',fontSize:'8px',cursor:'pointer',boxShadow:dagDeleteConfirmIdx===i?'0 0 0 3px rgba(239,68,68,.35)':'0 1px 4px rgba(0,0,0,.1)',color:dagDeleteConfirmIdx===i?'#fff':'#ef4444',fontWeight:'700',transition:'all .15s'}">✕</div></div>
                <!-- 普通输出端口 -->
                <div v-if="n.type!=='end'&&n.type!=='condition'&&dagCfgNodeIdx!==i" @mousedown.stop="dagPortOutDown(i,'out',$event)" :style="{position:'absolute',right:'-2.5px',top:'50%',transform:'translateY(-50%)',width:dagPortHover===i||dagEdgeDragging?'10px':'5px',height:dagPortHover===i||dagEdgeDragging?'10px':'5px',borderRadius:'50%',background:dagPortHover===i||dagEdgeDragging?'#10b981':'#9ca3af',border:dagPortHover===i||dagEdgeDragging?'2px solid #fff':'2px solid transparent',boxShadow:dagPortHover===i||dagEdgeDragging?'0 0 0 1px #10b981':'none',zIndex:3,transition:'all .15s',cursor:'grab'}"></div>
                <!-- 条件双输出 -->
                <div v-if="n.type==='condition'&&dagCfgNodeIdx!==i" style="position:absolute;left:75%;margin-left:-2.5px;top:18%;display:flex;align-items:center;gap:4px;z-index:3;white-space:nowrap;" @mousedown.stop="dagPortOutDown(i,'true',$event)"><div :style="{width:dagPortHover===i?'10px':'5px',height:dagPortHover===i?'10px':'5px',borderRadius:'50%',background:dagPortHover===i?'#10b981':'#9ca3af',border:dagPortHover===i?'2px solid #fff':'2px solid transparent',boxShadow:dagPortHover===i?'0 0 0 1px #10b981':'none',transition:'all .15s',cursor:'grab',flexShrink:0}"></div><span style="font-size:9px;color:#059669;font-weight:700;">满足</span></div>
                <div v-if="n.type==='condition'&&dagCfgNodeIdx!==i" style="position:absolute;left:75%;margin-left:-2.5px;top:66%;display:flex;align-items:center;gap:4px;z-index:3;white-space:nowrap;" @mousedown.stop="dagPortOutDown(i,'false',$event)"><div :style="{width:dagPortHover===i?'10px':'5px',height:dagPortHover===i?'10px':'5px',borderRadius:'50%',background:dagPortHover===i?'#f59e0b':'#9ca3af',border:dagPortHover===i?'2px solid #fff':'2px solid transparent',boxShadow:dagPortHover===i?'0 0 0 1px #f59e0b':'none',transition:'all .15s',cursor:'grab',flexShrink:0}"></div><span style="font-size:9px;color:#d97706;font-weight:700;">不满足</span></div>
              </div>
            </div>
          </div>
          </div>
        </div>
      </div>
      <div v-if="dagErrors.length" style="padding:10px 24px;background:var(--c-soft-red);border-top:1px solid #fecaca;flex-shrink:0;">
        <div style="font-size:12px;font-weight:600;color:#dc2626;margin-bottom:4px;">⚠️ 流程校验未通过：</div>
        <div v-for="(e,i) in dagErrors" :key="i" style="font-size:11px;color:#b91c1c;">· {{e}}</div>
      </div>
      <div style="display:flex;align-items:center;justify-content:flex-end;gap:8px;padding:14px 24px;border-top:1px solid var(--c-border-light);flex-shrink:0;">
        <button class="btn btn-sm" @click="dagFlowEdit=null" style="border:1px solid var(--c-border);background:var(--c-surface);">取消</button>
        <button class="tool-btn tool-btn-primary" @click="saveDagFlow" style="padding:7px 28px;">保存</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, toRaw, onMounted, onUnmounted, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useArmConfirm } from '../lib/arm.js'
import OctoDagEmpty from '../components/OctoDagEmpty.vue'

const app = useAppStore()
const { armed, press } = useArmConfirm()
const flows = ref([]); const renameId = ref(null); const renameVal = ref(''); const importInput = ref(null)

// ── 卡片列表方法 ──
onMounted(()=>load())
async function load(){try{flows.value=((await(await app.api('/api/v1/chains/flows')).json()).policies||[])}catch(e){}}
function cardClick(f){if(renameId.value===f.id){doRename(f);return};openEditor(f)}
async function openEditor(f){
  dagErrors.value=[];dagFlowNameErr.value=false
  try{configs.value=await(await app.api('/api/v1/extraction/configs')).json()}catch(e){}
  try{models.value=await(await app.api('/api/v1/extraction/models')).json()}catch(e){}
  if(!f){ const n=reactive({id:'',name:'未命名编排',enabled:true,config:{dag_nodes:[],dag_edges:[]}}); dagFlowEdit.value=n; dagSelected.value=-1; dagCfgNodeIdx.value=-1; _invalidateMaps(); dagZoom.value=1; dagPanX.value=0; dagPanY.value=0; return }
  const d=JSON.parse(JSON.stringify(toRaw(f))); if(!d.config||!d.config.dag_nodes){d.config=d.config||{};d.config.dag_nodes=[];d.config.dag_edges=[]}
  dagFlowEdit.value=reactive(d); dagSelected.value=-1; _invalidateMaps(); const v=d.config._view||{}; dagZoom.value=v.z||1; dagPanX.value=v.px||0; dagPanY.value=v.py||0; if(d.config.dag_nodes.length>0&&!v.z)nextTick(()=>dagFitView())
}
/* 行内改名是**乐观更新**（先改本地 `f.name` 再发请求）⇒ 失败必须说出来 + 把名字改回去，
   否则卡片上显示的是个**没存进去**的名字。 */
async function doRename(f){if(renameVal.value.trim()){const before=f.name;f.name=renameVal.value.trim();try{await app.api('/api/v1/chains/flows/'+f.id,{method:'PUT',body:{name:f.name}})}catch(e){f.name=before;app.t(e.message||'重命名失败','error')}};renameId.value=''}
/* 两击武装：首击只点亮（红实底 + 「确认删除」），二击才真删；4s 无第二击自动撤防。 */
function delToggle(f){if(!press('row'+f.id))return;delFlow(f)}
async function delFlow(f){try{await app.api('/api/v1/chains/flows/'+f.id,{method:'DELETE'});load()}catch(e){app.t(e.message||'删除编排失败','error')}}
async function copyFlow(f){const d=JSON.parse(JSON.stringify(f));d.id='';d.name=(f.name||'编排')+' (副本)';try{await app.api('/api/v1/chains/flows',{method:'POST',body:d});load()}catch(e){app.t(e.message||'复制编排失败','error')}}
function exportFlow(f){const b=new Blob([JSON.stringify(f,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=(f.name||'dag')+'.json';a.click()}
function pickImport(){importInput.value.click()}
/* 🔴 原来是**空 catch**：文件不是 JSON ⇒ 选中文件后「什么也没发生」。现在按两种失败分开说。 */
async function doImport(e){const f=e.target.files[0];if(!f)return;try{const d=JSON.parse(await f.text());d.id='';await app.api('/api/v1/chains/flows',{method:'POST',body:d});load()}catch(ex){app.t(/JSON|Unexpected|token/i.test(ex.message||'')?'导入失败：文件不是合法的 JSON':'导入失败：'+(ex.message||''),'error')}finally{e.target.value=''}}
/* ⛔ `@no-toast-ok` 理由：失败写进**这张卡片自己的** `f._aiSummary`（含 `分析失败：` 前缀），
   卡片当场显示这段文案 ⇒ 回执在同一处，弹 toast 等于把同一句话说两遍。 */
async function aiSummary(f){if(f._aiLoading)return;f._aiLoading=true;try{const r=await app.api('/api/v1/chains/dag/summarize',{method:'POST',body:{nodes:f.config?.dag_nodes||[],edges:f.config?.dag_edges||[]}});const d=await r.json();if(d.status==='success')f._aiSummary=d.summary;else f._aiSummary='分析失败'}catch(e){f._aiSummary='分析失败：'+(e.message||'AI 分析接口调用失败')}f._aiLoading=false}
function miniPos(f,nid){const nodes=f.config?.dag_nodes||[];const n=nodes.find(x=>x.id===nid);if(!n)return{x:0,y:40};if(!f._mini){const xs=nodes.map(x=>x.x),ys=nodes.map(x=>x.y);const minX=Math.min(...xs),maxX=Math.max(...xs)||400,minY=Math.min(...ys),maxY=Math.max(...ys)||200;const bw=Math.max(maxX-minX,50),bh=Math.max(maxY-minY,50);const cx=(minX+maxX)/2,cy=(minY+maxY)/2;f._mini={cx,cy,bw,bh};}const m=f._mini,scale=Math.min(260/m.bw,60/m.bh,1.5);return{x:Math.round((n.x-m.cx)*scale+150),y:Math.round((n.y-m.cy)*scale+40)}}

// ── DAG 画布状态 ──
const dagFlowEdit = ref(null)
const dagFlowNameErr = ref(false)
const dagZoom = ref(1); const dagPanX = ref(0); const dagPanY = ref(0)
const dagCanvasRef = ref(null)   // 画布视口容器（:62），供 dagZoomBy/dagFitView 读可视区
const dagTouch = reactive({on:false,id:null,sx:0,sy:0,px:0,py:0})   // 单指 pan（触屏，不重写 mousedown 体系）
const dagSelected = ref(-1); const dagCfgNodeIdx = ref(-1)
const dagDragging = ref(-1); const dagDragSX = ref(0); const dagDragSY = ref(0)
const dagEdgeDragging = ref(false); const dagEdgeFrom = ref({idx:-1,id:'',port:''})
const dagTempX = ref(0); const dagTempY = ref(0); const dagPortHover = ref(-1)
const dagHoveredEdge = ref(-1); let dagHoverTimer = null
const dagDeleteConfirmIdx = ref(-1); const dagExpanded = ref(false); const dagShowHelp = ref(false)
const dagCtxMenu = reactive({show:false,x:0,y:0})
const dagSpaceHeld = ref(false); const dagPanning = ref(false)
const dagDragType = ref(null)
let dagNodeIdCounter = 1; let _dagSavedFingerprint = ''; let dagAutoSaveTimer = null

// ── 节点配置数据 ──
const configs = ref([]); const models = ref([])
const dagNodeGroups = reactive([
  {label:'输入/输出',open:true,items:[{type:'start',name:'数据起始'},{type:'end',name:'结果输出'}]},
  {label:'处理节点',open:true,items:[{type:'task',name:'LLM提取'},{type:'condition',name:'条件分流'}]},
  {label:'流程控制',open:true,items:[{type:'split',name:'数据分流'},{type:'vote',name:'模型投票'},{type:'merge',name:'分支合并'}]},
  {label:'外部集成',open:true,items:[{type:'http',name:'HTTP请求'},{type:'transform',name:'模板转换'}]}
])
const dagHelpNodes = [
  {type:'start',desc:'数据入口，读取任务配置的数据源（数据库字段 / 文件上传 / 服务器目录）'},
  {type:'task',desc:'调用 LLM 执行结构化提取。可选提取配置、模型、重试次数与降级模型'},
  {type:'condition',desc:'按置信度阈值或提取字段值分流。满足→True端口，否则→False端口'},
  {type:'end',desc:'结果输出节点。落库(可选目标表+冲突策略) / 文件导出(CSV/JSON/Excel) / HTTP回调 / 仅展示'},
  {type:'split',desc:'将上游数据复制分发至多路下游，实现并行处理'},
  {type:'vote',desc:'多模型并行结果按策略择一输出：最高置信度 / 多数一致 / 加权 / 全票通过'},
  {type:'merge',desc:'多分支结果汇聚：Union去重 / 优先级覆盖 / 取首个非空 / 数组拼接'},
  {type:'http',desc:'调用外部 API（校验/通知/拉取补充数据）。支持 POST/GET/PUT + Headers + Body 模板'},
  {type:'transform',desc:'用 Jinja2 风格模板对提取字段做映射、拼接、过滤。支持 {{field}} 取值、if 条件、管道过滤器'}
]
const dagShortcuts = [
  {key:'拖拽节点',desc:'移动节点位置'},
  {key:'Space + 拖拽',desc:'平移画布'},
  {key:'滚轮',desc:'缩放画布 (30%~250%)'},
  {key:'点击节点',desc:'选中 / 取消选中'},
  {key:'双击节点',desc:'打开配置面板'},
  {key:'右键节点',desc:'复制 / 删除 / 清空连线'},
  {key:'拖拽输出端口',desc:'创建连线到目标节点'},
  {key:'点击连线中点',desc:'删除该连线'},
  {key:'Delete / Backspace',desc:'删除选中节点'},
  {key:'Ctrl+C',desc:'复制选中节点'},
  {key:'Escape',desc:'取消选中 / 关闭面板'},
  {key:'从左侧面板拖拽',desc:'在画布任意位置添加节点'}
]

// ── 核心工具函数 ──
function dagNodeColor(t){const m={start:'#6366f1',task:'#3b82f6',condition:'#f59e0b',end:'#10b981',retry:'#ef4444',vote:'#8b5cf6',merge:'#06b6d4',split:'#ec4899',http:'#f97316',transform:'#14b8a6'};return m[t]||'#6b7280'}
function nodeIcon(n){const m={start:'▶',task:'⚙',condition:'◇',end:'■',retry:'↻',vote:'⊕',merge:'∪',split:'⇉',http:'⇡',transform:'⇄'};return m[n.type||n]||'●'}
function dagNodeLabel(n){const m={start:'数据起始',task:'LLM提取',condition:'条件分流',end:'结果输出',vote:'模型投票',merge:'分支合并',split:'数据分流',http:'HTTP请求',transform:'模板转换'};return m[n.type]||n.type}
function dagNodeTooltip(n){const m={start:'唯一数据入口，读取数据源',task:'执行单模型结构化提取',condition:'按置信度/自定义字段路由分支',end:'输出结果：落库/导出/回调/展示',vote:'多模型并行结果择优',merge:'多分支结果汇聚融合',split:'复制数据分发至多路下游',http:'调用外部API校验提取结果或拉取补充数据',transform:'用模板语法对字段做映射/拼接/过滤/清洗'};return m[n.type]||''}

// ── 节点/边查找 ──
let _nodeMapCache=null
function _ensureMaps(){if(!_nodeMapCache&&dagFlowEdit.value){const cfg=dagFlowEdit.value.config;const nodes=(cfg&&cfg.dag_nodes)||[];_nodeMapCache=new Map();nodes.forEach(n=>_nodeMapCache.set(n.id,n))}}
function _invalidateMaps(){_nodeMapCache=null}
function getDagNode(id){_ensureMaps();return _nodeMapCache?(_nodeMapCache.get(id)||null):null}
function dagPortPosX(n,dir){const isCond=n.type==='condition';if(dir==='out')return n.x+(isCond?50:60);return n.x-(isCond?50:60)}
function dagBezier(x1,y1,x2,y2){const dx=Math.abs(x2-x1);let cp=Math.min(dx*0.2,50);if(cp<6)cp=6;const my=(y1+y2)/2;return'M'+x1+' '+y1+' C'+(x1+cp)+' '+my+','+(x2-cp)+' '+my+','+x2+' '+y2}
function dagEdgePath(e){const fn=getDagNode(e.from),tn=getDagNode(e.to);if(!fn||!tn)return'';return dagBezier(dagPortPosX(fn,'out'),fn.y,dagPortPosX(tn,'in'),tn.y)}
function dagEdgeMidpoint(e){const fn=getDagNode(e.from),tn=getDagNode(e.to);if(!fn||!tn)return{x:0,y:0};return{x:(dagPortPosX(fn,'out')+dagPortPosX(tn,'in'))/2,y:(fn.y+tn.y)/2}}
function dagTempEdgePath(){if(!dagEdgeFrom.value.id)return'';const fn=getDagNode(dagEdgeFrom.value.id);if(!fn)return'';return dagBezier(dagPortPosX(fn,'out'),fn.y,dagTempX.value,dagTempY.value)}

// ── 节点配置 ──
function getNodeConfigFields(n){if(!n)return{note:'',fields:[]};const t=n.type||'';
  if(t==='start')return{note:'数据入口，读取任务配置的数据源',fields:[]}
  if(t==='end'){
    const mode=n.output_mode||'save_to_db'
    const base=[{key:'output_mode',label:'输出方式',tag:'select',opts:[{v:'save_to_db',l:'落库'},{v:'export_file',l:'文件导出'},{v:'http_callback',l:'HTTP回调'},{v:'display_only',l:'仅展示'}]}]
    if(mode==='save_to_db')base.push({key:'target_table',label:'目标表名',tag:'text',ph:'extract_result'},{key:'conflict_strategy',label:'冲突处理',tag:'select',opts:[{v:'skip',l:'跳过已有'},{v:'overwrite',l:'覆盖'},{v:'append',l:'追加'}]})
    else if(mode==='export_file')base.push({key:'export_format',label:'导出格式',tag:'select',opts:[{v:'csv',l:'CSV'},{v:'json',l:'JSON'},{v:'xlsx',l:'Excel'}]},{key:'filename_template',label:'文件名模板',tag:'text',ph:'result_{{date}}'})
    else if(mode==='http_callback')base.push({key:'callback_url',label:'回调地址',tag:'text',ph:'https://your-api.com/notify'},{key:'callback_method',label:'请求方法',tag:'select',opts:[{v:'POST',l:'POST'},{v:'GET',l:'GET'}]})
    return{note:'',fields:base}
  }
  if(t==='task'){const cfs=configs.value||[];const mds=models.value||[];const cfg=cfs.find(c=>c.id===n.config_id);const modelOpts=mds.map(m=>({v:m.id,l:m.name}));const flds=[{key:'config_id',label:'提取配置',tag:'select',opts:[{v:'',l:'默认'}].concat(cfs.map(c=>({v:c.id,l:c.name})))},{key:'model_id',label:'模型',tag:'select',opts:[{v:'',l:'默认'}].concat(modelOpts)},{key:'max_retries',label:'重试次数',tag:'text',ph:'3'},{key:'retry_interval',label:'重试间隔(s)',tag:'text',ph:'5'},{key:'fallback_model_id',label:'降级模型',tag:'select',opts:[{v:'',l:'无'}].concat(modelOpts)}];const note=cfg&&cfg.fields?cfg.fields.length+' 个提取字段':'';return{note,fields:flds}}
  if(t==='condition'){const cf=n.cond_field||'confidence';const flds=[{key:'cond_field',label:'判断字段',tag:'select',opts:[{v:'confidence',l:'置信度'},{v:'extracted_field',l:'提取字段'}]}];if(cf==='extracted_field'){flds.push({key:'cond_field_name',label:'字段名',tag:'text',ph:'例: category'},{key:'cond_op',label:'条件',tag:'select',opts:[{v:'==',l:'等于'},{v:'!=',l:'不等于'},{v:'contains',l:'包含'}]},{key:'cond_value',label:'匹配值',tag:'text',ph:'期望值'})}else{flds.push({key:'cond_op',label:'条件',tag:'select',opts:[{v:'<',l:'<'},{v:'<=',l:'<='},{v:'>',l:'>'},{v:'>=',l:'>='},{v:'==',l:'=='}]},{key:'cond_value',label:'阈值',tag:'text',ph:'80'})}return{note:'满足走 True 端口，否则走 False',fields:flds}}
  if(t==='vote')return{note:'多路结果按策略择一输出',fields:[{key:'vote_strategy',label:'投票策略',tag:'select',opts:[{v:'highest_confidence',l:'最高置信度优先'},{v:'majority',l:'多数一致'},{v:'weighted',l:'加权投票'},{v:'unanimous',l:'全票通过'}]}]}
  if(t==='merge')return{note:'多路结果汇聚为一条',fields:[{key:'merge_strategy',label:'合并策略',tag:'select',opts:[{v:'union',l:'Union 拼接去重'},{v:'priority',l:'优先级覆盖'},{v:'first',l:'取首个非空'},{v:'concat',l:'数组拼接'}]}]}
  if(t==='http')return{note:'结果写入 extracted._http_response',fields:[{key:'http_url',label:'请求地址',tag:'text',ph:'https://api.example.com/verify'},{key:'http_method',label:'请求方法',tag:'select',opts:[{v:'POST',l:'POST'},{v:'GET',l:'GET'},{v:'PUT',l:'PUT'}]},{key:'http_headers',label:'请求头(JSON)',tag:'text',ph:'{"Authorization":"Bearer xxx"}'},{key:'http_body',label:'请求体模板',tag:'text',ph:'{"id":"{{extracted.id}}"}'}]}
  if(t==='transform')return{note:'使用 {{field}} 取值，支持 if 条件和管道过滤',fields:[{key:'transform_template',label:'转换模板',tag:'text',ph:'{"full_name":"{{last_name}}{{first_name}}"}'}]}
  return{note:'',fields:[]}
}

// ── 节点操作 ──
function addDagNode(type){const c=dagFlowEdit.value.config;if(!c.dag_nodes)c.dag_nodes=[];if((type==='start'||type==='end')&&c.dag_nodes.some(n=>n.type===type))return;const id='n'+Date.now()+'_'+(dagNodeIdCounter++);const z=dagZoom.value||1,px=dagPanX.value||0,py=dagPanY.value||0;const cx=340/z-px,cy=210/z-py;c.dag_nodes.push({id,type,x:cx+c.dag_nodes.length*20,y:cy+c.dag_nodes.length*15});dagSelected.value=c.dag_nodes.length-1;_invalidateMaps()}
function dagCopyNode(){if(dagSelected.value<0)return;const c=dagFlowEdit.value.config;const src=JSON.parse(JSON.stringify(c.dag_nodes[dagSelected.value]));src.id='n'+Date.now()+'_'+(dagNodeIdCounter++);src.x+=50;src.y+=40;c.dag_nodes.push(src);dagSelected.value=c.dag_nodes.length-1;dagDeleteConfirmIdx.value=-1;_invalidateMaps()}
function dagDeleteToggle(i){if(dagDeleteConfirmIdx.value===i){const c=dagFlowEdit.value.config;const n=c.dag_nodes[i];c.dag_nodes.splice(i,1);c.dag_edges=(c.dag_edges||[]).filter(e=>e.from!==n.id&&e.to!==n.id);dagSelected.value=-1;dagDeleteConfirmIdx.value=-1;_invalidateMaps()}else{dagDeleteConfirmIdx.value=i}}
function dagNodeClick(i,e){e.stopPropagation();dagSelected.value=dagSelected.value===i?-1:i}
function dagNodeDown(i,e){if(e.button!==0)return;if(dagSpaceHeld.value)return;dagDragging.value=i;dagDragSX.value=e.clientX;dagDragSY.value=e.clientY;e.preventDefault()}
function dagCanvasMouseDown(e){if(e.button!==0)return;if(e.target!==e.currentTarget&&!e.target.closest('svg,rect,pattern'))return;if(dagSpaceHeld.value){dagPanning.value=true;dagDragSX.value=e.clientX;dagDragSY.value=e.clientY;e.preventDefault()}}
function dagNodeCtxMenu(i,e){e.preventDefault();e.stopPropagation();dagSelected.value=i;dagCtxMenu.show=true;dagCtxMenu.x=e.offsetX;dagCtxMenu.y=e.offsetY}
function dagCfgOpen(i,e){e.stopPropagation();const n=dagFlowEdit.value.config.dag_nodes[i];if(!n.config_id)n.config_id='';if(!n.model_id)n.model_id='';if(!n.cond_op)n.cond_op='<';if(!n.cond_value)n.cond_value='';dagSelected.value=i;dagCfgNodeIdx.value=dagCfgNodeIdx.value===i?-1:i}
function dagClearEdges(i){if(i<0)return;const n=dagFlowEdit.value.config.dag_nodes[i];dagFlowEdit.value.config.dag_edges=(dagFlowEdit.value.config.dag_edges||[]).filter(e=>e.from!==n.id&&e.to!==n.id);_invalidateMaps()}

// ── 连线操作 ──
function dagPortOutDown(i,port,e){e.stopPropagation();e.preventDefault();const n=dagFlowEdit.value.config.dag_nodes[i];dagEdgeDragging.value=true;dagEdgeFrom.value={idx:i,id:n.id,port};dagTempX.value=dagPortPosX(n,'out');dagTempY.value=n.y;dagDragging.value=-1}
function dagPortInUp(i,e){e.stopPropagation();if(!dagEdgeDragging.value)return;const tn=dagFlowEdit.value.config.dag_nodes[i];const fromId=dagEdgeFrom.value.id;const port=dagEdgeFrom.value.port;if(tn.id===fromId||tn.type==='start'){dagEdgeDragging.value=false;return}const edges=dagFlowEdit.value.config.dag_edges||[];if(edges.some(e=>e.from===fromId&&e.to===tn.id)){dagEdgeDragging.value=false;return}dagFlowEdit.value.config.dag_edges=edges.filter(e=>!(e.to===tn.id&&e.from===fromId));dagFlowEdit.value.config.dag_edges.push({from:fromId,to:tn.id,port:port!=='out'?port:undefined});dagEdgeDragging.value=false;_invalidateMaps()}
function dagDeleteEdge(idx){const edges=dagFlowEdit.value.config.dag_edges||[];edges.splice(idx,1);dagHoveredEdge.value=-1;_invalidateMaps()}

// ── 画布操作 ──
function dagMouseMove(e){const z=dagZoom.value||1;const r=e.currentTarget.getBoundingClientRect();const mx=e.clientX-r.left,my=e.clientY-r.top;if(dagEdgeDragging.value){dagTempX.value=Math.round(mx/z);dagTempY.value=Math.round(my/z);return}if(dagPanning.value){dagPanX.value+=(e.clientX-dagDragSX.value)/z;dagPanY.value+=(e.clientY-dagDragSY.value)/z;dagDragSX.value=e.clientX;dagDragSY.value=e.clientY;return}if(dagDragging.value<0)return;const c=dagFlowEdit.value.config;if(!c||!c.dag_nodes)return;const dx=(e.clientX-dagDragSX.value)/z,dy=(e.clientY-dagDragSY.value)/z;const n=c.dag_nodes[dagDragging.value];if(n){n.x=Math.round(n.x+dx);n.y=Math.round(n.y+dy)}dagDragSX.value=e.clientX;dagDragSY.value=e.clientY}
function dagMouseUp(){dagDragging.value=-1;dagEdgeDragging.value=false;dagPanning.value=false}
function edgeHoverIn(ei){if(dagHoverTimer)clearTimeout(dagHoverTimer);dagHoveredEdge.value=ei}
function edgeHoverOut(){dagHoverTimer=setTimeout(()=>{dagHoveredEdge.value=-1},150)}
function edgeDelHoverIn(){if(dagHoverTimer)clearTimeout(dagHoverTimer)}
function edgeDelHoverOut(){dagHoverTimer=setTimeout(()=>{dagHoveredEdge.value=-1},150)}
function edgeDelClick(){if(dagHoverTimer)clearTimeout(dagHoverTimer);dagDeleteEdge(dagHoveredEdge.value)}
function dagCanvasClick(){dagSelected.value=-1;dagDeleteConfirmIdx.value=-1;dagCtxMenu.show=false;dagCfgNodeIdx.value=-1;dagEdgeDragging.value=false}
function dagCanvasDrop(e){e.preventDefault();if(!dagDragType.value)return;const z=dagZoom.value||1,px=dagPanX.value||0,py=dagPanY.value||0;const x=Math.round(e.offsetX/z-px),y=Math.round(e.offsetY/z-py);const c=dagFlowEdit.value.config;if(!c.dag_nodes)c.dag_nodes=[];const id='n'+Date.now()+'_'+(dagNodeIdCounter++);c.dag_nodes.push({id,type:dagDragType.value,x,y});dagSelected.value=c.dag_nodes.length-1;dagDragType.value=null;_invalidateMaps()}
function dagWheel(e){const z=dagZoom.value||1;dagZoom.value=Math.max(0.3,Math.min(2.5,z+(e.deltaY>0?-0.1:0.1)))}
function dagResetView(){dagZoom.value=1;dagPanX.value=0;dagPanY.value=0;dagSelected.value=-1}
// 缩放（±钮）：以可视区中心为锚缩放（screen=(world+panX)*zoom）
function dagZoomBy(d){const box=dagCanvasRef.value;if(!box)return
  const z=dagZoom.value||1,nz=Math.max(0.3,Math.min(2.5,z+d))
  const cxn=(box.clientWidth/2)/z-dagPanX.value,cyn=(box.clientHeight/2)/z-dagPanY.value
  dagZoom.value=nz;dagPanX.value=(box.clientWidth/2)/nz-cxn;dagPanY.value=(box.clientHeight/2)/nz-cyn}
// 适配视图：bbox→scale 对齐可视区（与 DagView.calcPrevFit / miniPos 同款公式，读实际容器）
function dagFitView(){const box=dagCanvasRef.value;if(!box)return
  const ns=(dagFlowEdit.value?.config?.dag_nodes)||[]
  if(!ns.length){dagResetView();return}
  const xs=ns.map(n=>n.x),ys=ns.map(n=>n.y)
  const minX=Math.min(...xs),maxX=Math.max(...xs),minY=Math.min(...ys),maxY=Math.max(...ys)
  const bw=Math.max(maxX-minX,60),bh=Math.max(maxY-minY,60),pad=24
  const s=Math.max(0.3,Math.min(2.5,Math.min((box.clientWidth-2*pad)/bw,(box.clientHeight-2*pad)/bh)))
  dagZoom.value=s;dagPanX.value=(box.clientWidth/2)/s-(minX+maxX)/2;dagPanY.value=(box.clientHeight/2)/s-(minY+maxY)/2}
// 单指 pan（触屏）：仅空白/网格触发（与 dagCanvasMouseDown 同款 target 判定）；pan 时才 preventDefault，勿拦 palette/节点原生滚动与 tap
function dagTouchStart(e){if(e.touches.length!==1)return;const t=e.touches[0],tg=e.target
  if(tg!==e.currentTarget&&tg.tagName!=='svg'&&!tg.closest('svg,rect,pattern'))return
  dagTouch.on=true;dagTouch.id=t.identifier;dagTouch.sx=t.clientX;dagTouch.sy=t.clientY
  dagTouch.px=dagPanX.value;dagTouch.py=dagPanY.value}
function dagTouchMove(e){if(!dagTouch.on)return;const z=dagZoom.value||1
  const t=[...e.touches].find(x=>x.identifier===dagTouch.id);if(!t){dagTouch.on=false;return}
  e.preventDefault()
  dagPanX.value=dagTouch.px+(t.clientX-dagTouch.sx)/z;dagPanY.value=dagTouch.py+(t.clientY-dagTouch.sy)/z}
function dagTouchEnd(){dagTouch.on=false}
function dagContextStart(e){e.preventDefault();if(dagCfgNodeIdx.value>=0){dagCfgNodeIdx.value=-1;return}}

// ── 快捷键 ──
function onKeyDown(e){if(!dagFlowEdit.value)return;if(e.target.tagName==='INPUT'||e.target.tagName==='TEXTAREA')return;if(e.key==='Delete'||e.key==='Backspace'){if(dagSelected.value>=0){e.preventDefault();dagDeleteToggle(dagSelected.value)}}else if(e.key==='Escape'){dagSelected.value=-1;dagCfgNodeIdx.value=-1;dagCtxMenu.show=false;dagDeleteConfirmIdx.value=-1}else if(e.key===' '&&!e.repeat){e.preventDefault();dagSpaceHeld.value=true}else if((e.ctrlKey||e.metaKey)&&e.key==='c'&&dagSelected.value>=0){e.preventDefault();dagCopyNode()}}
function onKeyUp(e){if(e.key===' '){dagSpaceHeld.value=false;dagPanning.value=false;dagDragging.value=-1}}

// ── 保存 ──
function _dagTrimForSave(nodes){return(nodes||[]).map(n=>{const t={id:n.id,type:n.type,x:n.x,y:n.y};if(n.config_id)t.config_id=n.config_id;if(n.model_id)t.model_id=n.model_id;if(n.max_retries)t.max_retries=n.max_retries;if(n.retry_interval)t.retry_interval=n.retry_interval;if(n.fallback_model_id)t.fallback_model_id=n.fallback_model_id;if(n.cond_field)t.cond_field=n.cond_field;if(n.cond_field_name)t.cond_field_name=n.cond_field_name;if(n.cond_op)t.cond_op=n.cond_op;if(n.cond_value)t.cond_value=n.cond_value;if(n.vote_strategy)t.vote_strategy=n.vote_strategy;if(n.merge_strategy)t.merge_strategy=n.merge_strategy;if(n.http_url)t.http_url=n.http_url;if(n.http_method)t.http_method=n.http_method;if(n.http_headers)t.http_headers=n.http_headers;if(n.http_body)t.http_body=n.http_body;if(n.transform_template)t.transform_template=n.transform_template;if(n.output_mode)t.output_mode=n.output_mode;if(n.target_table)t.target_table=n.target_table;if(n.conflict_strategy)t.conflict_strategy=n.conflict_strategy;if(n.export_format)t.export_format=n.export_format;if(n.filename_template)t.filename_template=n.filename_template;if(n.callback_url)t.callback_url=n.callback_url;if(n.callback_method)t.callback_method=n.callback_method;return t})}
function dagAutoSave(){if(!dagFlowEdit.value||!dagFlowEdit.value.id)return;clearTimeout(dagAutoSaveTimer);dagAutoSaveTimer=setTimeout(()=>{const p=dagFlowEdit.value;if(!p||!p.id)return;const fp=JSON.stringify({n:p.config.dag_nodes,e:p.config.dag_edges,z:{z:dagZoom.value||1,px:dagPanX.value||0,py:dagPanY.value||0}});if(fp===_dagSavedFingerprint)return;p.config._view={z:dagZoom.value||1,px:dagPanX.value||0,py:dagPanY.value||0};const body=JSON.parse(JSON.stringify(p));body.config.dag_nodes=_dagTrimForSave(body.config.dag_nodes);/* 🔴 自动保存（抽屉 mouseleave 触发，不是按钮）**不能静默**：失败时用户的改动**没进库**，
   而 `_dagSavedFingerprint` 已经把这一版记成「存过了」⇒ 下次 mouseleave 也不再重试，最后是无声丢改动。
   ⇒ 失败要说出来 + 把指纹清掉让它还能再试。同文案会被队列合并成 ×N，不会刷屏。 */
      _dagSavedFingerprint=fp
      app.api('/api/v1/chains/flows/'+p.id,{method:'PUT',body:body}).catch(e=>{_dagSavedFingerprint='';app.t(e.message||'自动保存失败，请点「保存」','error')})},800)}
function validateDag(){
  const nodes=dagFlowEdit.value?.config?.dag_nodes||[];
  const edges=dagFlowEdit.value?.config?.dag_edges||[];
  const errors=[];
  if(!nodes.length){errors.push('画布为空，请从左侧面板添加节点');return errors}
  if(!nodes.some(n=>n.type==='start'))errors.push('缺少「数据起始」节点');
  // 连通性检查：每条边的两端节点必须存在
  const nodeIds=new Set(nodes.map(n=>n.id));
  edges.forEach(e=>{
    if(!nodeIds.has(e.from))errors.push('连线起点节点不存在');
    if(!nodeIds.has(e.to))errors.push('连线终点节点不存在');
  });
  // 孤立节点检查：非起始节点必须至少连一条线
  const connected=new Set();edges.forEach(e=>{connected.add(e.from);connected.add(e.to)});
  const orphan=nodes.filter(n=>n.type!=='start'&&!connected.has(n.id));
  orphan.forEach(n=>errors.push('「'+dagNodeLabel(n)+'」未连接任何线'));
  return errors
}
const dagErrors=ref([])
async function saveDagFlow(){const p=dagFlowEdit.value;if(!p||!(p.name||'').trim()){dagFlowNameErr.value=true;return}dagFlowNameErr.value=false;const errs=validateDag();if(errs.length){dagErrors.value=errs;return}dagErrors.value=[];p.config._view={z:dagZoom.value||1,px:dagPanX.value||0,py:dagPanY.value||0};const isNew=!p.id;const url=isNew?'/api/v1/chains/flows':'/api/v1/chains/flows/'+p.id;const body=JSON.parse(JSON.stringify(p));body.config.dag_nodes=_dagTrimForSave(body.config.dag_nodes);try{await app.api(url,{method:isNew?'POST':'PUT',body:body});dagFlowEdit.value=null;load()}catch(e){app.t(e.message||'保存编排失败','error')}}  // 抽屉保持打开：图还在，改完能直接再存

// ── 生命周期 ──
onMounted(async()=>{await load();document.addEventListener('keydown',onKeyDown);document.addEventListener('keyup',onKeyUp);if(app._autoEditFlowId){const fid=app._autoEditFlowId;app._autoEditFlowId=null;const f=flows.value.find(x=>x.id===fid);if(f)openEditor(f)}else if(app._autoCreateFlow){app._autoCreateFlow=null;openEditor(null)}})
onUnmounted(()=>{document.removeEventListener('keydown',onKeyDown);document.removeEventListener('keyup',onKeyUp)})
</script>

<style scoped>
.act-btn { width: 24px; height: 24px; border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: pointer; font-size: 12px; transition: all .15s; }
.act-btn :deep(svg) { width: 12px; height: 12px; }
.act-btn.del { background: rgba(239,68,68,.08); color: #ef4444; }
/* 武装态（`App.vue` 里的全局 .arm-on 负责红底白字，!important 压得住上面这条）
   只补尺寸：24 圆钮放不下「确认删除」，长成小胶囊。 */
.act-btn.del.arm-on { width: auto; min-width: 64px; padding: 0 8px; border-radius: 8px; }
.act-btn.copy { background: rgba(59,130,246,.08); color: #3b82f6; }
.act-btn.export { background: rgba(16,185,129,.08); color: #10b981; }
.act-btn.ai { background: rgba(124,58,237,.08); color: #7c3aed; }
.spinner { display: inline-block; width: 12px; height: 12px; border: 2px solid #7c3aed; border-top-color: transparent; border-radius: 50%; animation: spin .6s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@keyframes dragIn { from { transform: translateX(40px); opacity: 0; } to { transform: translateX(0); opacity: 1; } }
/* 列表卡 grid 自身无滚动容器 → 矮屏整页被裁；scoped 只命中本视图 main-body（编辑抽屉不在其内） */
.main-body{ overflow-y:auto; }
</style>
