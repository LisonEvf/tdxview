import { createRoot } from 'react-dom/client';
import App from './App';
import './styles.css';

const container = document.getElementById('root');
if (!container) throw new Error('Root container missing');

if (typeof window !== 'undefined' && !window.tdxview) {
  container.innerHTML =
    '<div style="padding:48px;color:#d1d4dc;background:#0e1016;min-height:100vh;font-family:Segoe UI,Microsoft YaHei,sans-serif">' +
    '<h1 style="margin:0 0 12px">TDXView</h1>' +
    '<p style="color:#8b92a8;line-height:1.7">请在 TDXView 桌面客户端中打开此页面（npm start）。<br/>浏览器页面没有本地行情 IPC 通道。</p>' +
    '</div>';
} else {
  createRoot(container).render(<App />);
}
