const HandbookPanel = {
  props: ['sections'],
  template: `
    <div>
      <div class="rc-card rc-trial-banner">
        <h3>试铸不得出厂</h3>
        <p>黄绳耳标（试铸批次）仍在时，不得贴可出标签；库页「合格待出」绿块保持空置。指标台的绿块不得盖过本条须知。</p>
      </div>
      <div class="rc-card" v-for="s in sections" :key="s.id"><h3>{{ s.title }}</h3><p>{{ s.body }}</p></div>
    </div>`
};
