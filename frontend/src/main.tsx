// React 应用入口：把 <App/> 挂载到 index.html 的 #root 元素，StrictMode 开启开发期检查
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'   // 全局样式（Tailwind 主题 + 滚动条）
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
