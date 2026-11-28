window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["playlists-view"] = {
  template: `
  <div>
    <div class="panel">
      <h2>播放清单</h2>
      <p class="lead">有序素材序列；过渡须为合法枚举且条目账实齐备，置为可播后才能发布上屏。</p>
      <div class="row-form">
        <input v-model="form.code" placeholder="编码" />
        <input v-model="form.title" placeholder="标题" />
        <select v-model="form.transition">
          <option v-for="t in transitions" :key="t" :value="t">{{ t }}</option>
        </select>
        <button class="primary" @click="create">登记草稿清单</button>
      </div>
      <p class="err" v-if="error">{{ error }}</p>
    </div>
    <div class="panel">
      <table>
        <thead><tr><th>编码</th><th>标题</th><th>状态</th><th>过渡</th><th>枚举</th><th>条目数</th><th>负责人</th><th>置可播（甲）</th><th>影子草案（乙）</th></tr></thead>
        <tbody>
          <tr v-for="p in items" :key="p.id">
            <td>{{ p.code }}</td>
            <td>{{ p.title }}</td>
            <td>{{ p.status }}</td>
            <td>{{ p.transition }}（{{ p.transition_label }}）</td>
            <td>
              <span :class="p.transition_valid ? 'badge ok' : 'badge bad'">
                {{ p.transition_valid ? "合法" : "非法枚举" }}
              </span>
            </td>
            <td>{{ p.item_count }}</td>
            <td>{{ p.owner }}</td>
            <td>
              <select v-model="readyTrans[p.id]">
                <option v-for="t in transitions" :key="t" :value="t">{{ t }}</option>
              </select>
              <button class="primary" @click="markReady(p)">置可播</button>
            </td>
            <td>
              <input v-model="shadowTrans[p.id]" placeholder="草案过渡" style="width:90px" />
              <button class="ghost" @click="openShadow(p)">沉草案</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="panel">
      <h3>影子过渡草案仓（乙路径）</h3>
      <p class="lead">正式可播标记零改；枚举校正后才可升正原子落正式区。</p>
      <table>
        <thead><tr><th>ID</th><th>清单</th><th>草案过渡</th><th>枚举</th><th>状态</th><th>校正</th><th>升正</th></tr></thead>
        <tbody>
          <tr v-for="s in shadows" :key="s.id">
            <td>{{ s.id }}</td>
            <td>{{ s.playlist_code }}</td>
            <td>{{ s.transition_draft }}</td>
            <td>
              <span :class="s.transition_draft_valid ? 'badge ok' : 'badge bad'">
                {{ s.transition_draft_valid ? "合法" : "非法" }}
              </span>
            </td>
            <td>{{ s.status }}</td>
            <td>
              <select v-model="correctTrans[s.id]">
                <option v-for="t in transitions" :key="t" :value="t">{{ t }}</option>
              </select>
              <button class="ghost" :disabled="s.status !== 'open'" @click="correct(s)">校正</button>
            </td>
            <td>
              <button class="primary" :disabled="s.status !== 'open'" @click="promote(s)">升正</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`,
  data() {
    return {
      items: [],
      shadows: [],
      transitions: ["cut", "fade", "slide_left", "slide_up"],
      form: { code: "", title: "", transition: "cut" },
      readyTrans: {},
      shadowTrans: {},
      correctTrans: {},
      error: ""
    };
  },
  async mounted() { await this.reload(); },
  methods: {
    async reload() {
      this.items = (await SB.api("/api/playlists")).items;
      this.shadows = (await SB.api("/api/playlists/transition-shadows")).items;
      for (const p of this.items) {
        this.readyTrans[p.id] = this.readyTrans[p.id] || "fade";
        this.shadowTrans[p.id] = this.shadowTrans[p.id] || "slide_diag";
      }
      for (const s of this.shadows) {
        this.correctTrans[s.id] = this.correctTrans[s.id] || "fade";
      }
    },
    async create() {
      this.error = "";
      try {
        await SB.api("/api/playlists", { method: "POST", body: JSON.stringify(this.form) });
        this.form = { code: "", title: "", transition: "cut" };
        await this.reload();
      } catch (e) { this.error = e.message; }
    },
    async markReady(p) {
      this.error = "";
      try {
        await SB.api(`/api/playlists/${p.id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: "ready", transition: this.readyTrans[p.id] })
        });
        await this.reload();
      } catch (e) {
        this.error = `清单 ${p.code} 置可播被拒：${e.message}`;
      }
    },
    async openShadow(p) {
      this.error = "";
      try {
        await SB.api(`/api/playlists/${p.id}/transition-shadows`, {
          method: "POST",
          body: JSON.stringify({ transition: this.shadowTrans[p.id] })
        });
        await this.reload();
      } catch (e) {
        this.error = `清单 ${p.code} 沉草案被拒：${e.message}`;
      }
    },
    async correct(s) {
      this.error = "";
      try {
        await SB.api(`/api/playlists/transition-shadows/${s.id}`, {
          method: "PATCH",
          body: JSON.stringify({ transition_draft: this.correctTrans[s.id] })
        });
        await this.reload();
      } catch (e) { this.error = e.message; }
    },
    async promote(s) {
      this.error = "";
      try {
        await SB.api(`/api/playlists/transition-shadows/${s.id}/promote`, {
          method: "POST",
          body: "{}"
        });
        await this.reload();
      } catch (e) {
        this.error = `草案 ${s.id} 升正被拒：${e.message}`;
      }
    }
  }
};
