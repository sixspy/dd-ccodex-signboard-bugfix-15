window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["dashboard-view"] = {
  template: `
  <div class="panel">
    <h2>总览</h2>
    <p class="lead">{{ meta.skeleton || "加载中…" }}</p>
    <div class="stats">
      <div class="stat" v-for="s in cards" :key="s.k" :class="{ 'stat-bad': s.bad }">
        <b>{{ s.v }}</b><span>{{ s.l }}</span>
      </div>
    </div>
  </div>`,
  data() { return { meta: {}, cards: [] }; },
  async mounted() {
    const d = await SB.api("/api/dashboard");
    this.meta = d;
    this.cards = [
      { k: "screens", l: "屏幕总数", v: d.screens },
      { k: "online", l: "在线屏幕", v: d.online_screens },
      { k: "assets", l: "可播素材", v: d.ready_assets },
      { k: "pubs", l: "正式发布", v: d.official_publications },
      { k: "shadows", l: "待升正影子", v: d.open_shadows },
      { k: "ov", l: "生效覆盖", v: d.active_overrides },
      { k: "bad", l: "非法过渡清单", v: d.illegal_transition_playlists, bad: d.illegal_transition_playlists > 0 },
      { k: "badready", l: "非法过渡仍可播", v: d.illegal_transition_ready, bad: d.illegal_transition_ready > 0 },
      { k: "tshadows", l: "待升正过渡草案", v: d.open_transition_shadows },
    ];
  }
};
