/* Template management — no store dependencies */
export const templatesModule = {
  templates: [],
  selectedTplId: '',

  insightTemplates: [],
  insightTemplateId: '',

  async loadTemplates() {
    try {
      this.templates = await fetch('/api/v1/prompts').then(r => r.json());
    } catch (e) { }
  },

  async loadInsightTemplates() {
    try {
      this.insightTemplates = await fetch('/api/v1/insight-templates').then(r => r.json());
    } catch (e) { }
  },

  saveParamTemplate(name, question, sql) {
    this.paramTemplates.unshift({ id: Date.now().toString(36), name, question, sql });
    if (this.paramTemplates.length > 50) this.paramTemplates.length = 50;
    localStorage.setItem('nl2sql-params', JSON.stringify(this.paramTemplates));
    this.toast?.('模板已保存', 'success');
  },

  deleteParamTemplate(id) {
    this.paramTemplates = this.paramTemplates.filter(t => t.id !== id);
    localStorage.setItem('nl2sql-params', JSON.stringify(this.paramTemplates));
  },

  applyParamTemplate(tpl) {
    this._fillInput?.(tpl.question);
    this.question = tpl.question;
  },

  followUp(query) {
    this._fillInput?.(query);
    this.question = query;
    this.doQuery?.(query);
  },
};
