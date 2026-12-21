import { createRoot } from 'react-dom/client';
import App from './App';
import { AppProvider } from './lib/app-context';
import './styles/global.css';

const container = document.getElementById('root');
if (!container) {
  throw new Error('找不到应用挂载节点 #root');
}

createRoot(container).render(
  <AppProvider>
    <App />
  </AppProvider>,
);
