import { api } from "../api.js";
const { ref, onMounted, defineComponent } = Vue;
export function createWarehouseBay() {
  return defineComponent({
    name: "WarehouseBay",
    setup() {
      const bays = ref([]);
      const puts = ref([]);
      const edgeMissing = ref(0);
      const jointLockKey = ref("货位成品联写互斥");
      const bayForm = ref({ bay_code: "", capacity: 200 });
      const putForm = ref({ inspect_lot_id: 1, bay_code: "W-A1", qty: 5 });
      const msg = ref("");
      async function load() {
        const res = await api("/api/warehouse");
        bays.value = res.bays || [];
        puts.value = res.puts || [];
        edgeMissing.value = res.edge_missing || 0;
        jointLockKey.value = res.joint_lock_key || jointLockKey.value;
      }
      async function createBay() { await api("/api/warehouse/bays", { method: "POST", body: bayForm.value }); await load(); }
      async function put() {
        msg.value = "";
        try {
          await api("/api/locks/acquire", { method: "POST", body: { lock_key: jointLockKey.value, ttl_seconds: 180 } });
          await api("/api/warehouse/puts", { method: "POST", body: putForm.value });
          await load();
        } catch (e) { msg.value = e.message; }
      }
      onMounted(load);
      return { bays, puts, edgeMissing, jointLockKey, bayForm, putForm, msg, createBay, put };
    },
    template: `
    <div class="panel">
      <h3>货位仓</h3>
      <p class="muted">货位占用与窑次成品边同事务联写；入仓前须持「{{ jointLockKey }}」。</p>
      <p v-if="edgeMissing > 0" class="tag-bad">账实分裂：{{ edgeMissing }} 笔货位占用缺窑次成品边</p>
      <div class="row">
        <div><label>货位码</label><input v-model="bayForm.bay_code" /></div>
        <div><label>容量</label><input type="number" v-model.number="bayForm.capacity" /></div>
        <div><label>&nbsp;</label><button class="primary" @click="createBay">新货位</button></div>
      </div>
      <div class="row" style="margin-top:10px">
        <div><label>检选批次ID</label><input type="number" v-model.number="putForm.inspect_lot_id" /></div>
        <div><label>货位</label><input v-model="putForm.bay_code" /></div>
        <div><label>数量</label><input type="number" v-model.number="putForm.qty" /></div>
        <div><label>&nbsp;</label><button class="ghost" @click="put">入仓</button></div>
      </div>
      <p class="tag-bad" v-if="msg">{{ msg }}</p>
    </div>
    <div class="panel">
      <table>
        <thead><tr><th>ID</th><th>检选批次</th><th>货位</th><th>数量</th><th>窑次成品边</th><th>时间</th></tr></thead>
        <tbody>
          <tr v-for="p in puts" :key="p.id">
            <td>{{ p.id }}</td><td>{{ p.inspect_lot_id }}</td><td>{{ p.bay_code }}</td><td>{{ p.qty }}</td>
            <td :class="p.edge_ok ? 'tag-ok' : 'tag-bad'">{{ p.edge_ok ? '已联写·窑次#' + p.edge_firing_id : '缺边·账实分裂' }}</td>
            <td class="muted">{{ p.created_at }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="grid">
      <div class="panel" v-for="b in bays" :key="b.id">
        <strong>{{ b.bay_code }}</strong>
        <p class="muted">已用 {{ b.used }} / {{ b.capacity }}</p>
      </div>
    </div>`,
  });
}
