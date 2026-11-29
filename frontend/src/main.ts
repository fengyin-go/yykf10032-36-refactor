import { createApp } from 'vue'

import App from './App.vue'
import router from './router'
import './styles/global.css'

const app = createApp(App)
app.use(router)
// 整套工作台共享一个组件实例，靠路由参数切换业务模块；
// 组件内部按 moduleKey 重建列表、筛选和动作回执。
app.mount('#app')
