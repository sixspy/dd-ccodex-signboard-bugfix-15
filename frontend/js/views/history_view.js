window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["history-view"] = {
  template: `
  <div class="panel">
    <h2>变更历史</h2>
    <p class="lead">发布、撤屏、覆盖与台账变更同源可追溯；可只看过渡枚举收口链路。</p>
    <div class="row-form">
      <label>实体
        <select v-model="entityKind" @change="reload">
          <option value="">全部</option>
          <option value="playlist">playlist</option>
          <option value="transition_shadow">transition_shadow</option>
          <option value="publication">publication</option>
          <option value="asset">asset</option>
        </select>
      </label>
      <label>动作
        <select v-model="action" @change="reload">
          <option value="">全部</option>
          <option v-for="a in transitionActions" :key="a" :value="a">{{ a }}</option>
        </select>
      </label>
      <button class="ghost" @click="reset">清除过滤</button>
    </div>
    <table>
      <thead><tr><th>ID</th><th>实体</th><th>动作</th><th>详情</th><th>操作者</th></tr></thead>
      <tbody>
        <tr v-for="h in items" :key="h.id">
          <td>{{ h.id }}</td><td>{{ h.entity_kind }}#{{ h.entity_id }}</td>
          <td>
            <span :class="h.action === 'transition_mutex_loser' ? 'badge bad' : ''">{{ h.action }}</span>
          </td>
          <td>{{ h.detail }}</td><td>{{ h.actor }}</td>
        </tr>
      </tbody>
    </table>
  </div>`,
  data() {
    return { items: [], entityKind: "", action: "", transitionActions: [] };
  },
  async mounted() { await this.reload(); },
  methods: {
    async reload() {
      const params = new URLSearchParams();
      if (this.entityKind) params.set("entity_kind", this.entityKind);
      if (this.action) params.set("action", this.action);
      const qs = params.toString() ? "?" + params.toString() : "";
      const data = await SB.api("/api/history" + qs);
      this.items = data.items;
      this.transitionActions = data.transition_actions || [];
    },
    async reset() {
      this.entityKind = ""; this.action = "";
      await this.reload();
    }
  }
};
