/* Drag-resize handlers — no store dependencies */
export const resizeModule = {
  startResizeY(e) {
    const handle = e.target;
    handle.classList.add('active');
    const startY = e.clientY;
    const convEl = handle.previousElementSibling;
    const schemaEl = handle.nextElementSibling;
    const convH = convEl.offsetHeight;
    const schemaH = schemaEl.offsetHeight;
    const total = convH + schemaH;

    const onMove = (ev) => {
      const delta = ev.clientY - startY;
      const newConvH = Math.max(60, Math.min(total - 60, convH + delta));
      convEl.style.flex = 'none';
      convEl.style.height = newConvH + 'px';
      schemaEl.style.flex = 'none';
      schemaEl.style.height = (total - newConvH) + 'px';
    };
    const onUp = () => {
      handle.classList.remove('active');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  },

  startResizeY0(e) {
    const handle = e.target;
    handle.classList.add('active');
    const startY = e.clientY;
    const chatEl = handle.previousElementSibling;
    const controlsEl = handle.nextElementSibling;
    const chatH = chatEl.offsetHeight;
    const controlsH = controlsEl.offsetHeight;
    const total = chatH + controlsH;

    const onMove = (ev) => {
      const delta = ev.clientY - startY;
      const newChatH = Math.max(80, Math.min(total - 30, chatH + delta));
      chatEl.style.height = newChatH + 'px';
      chatEl.style.flex = 'none';
      controlsEl.style.height = (total - newChatH) + 'px';
    };
    const onUp = () => {
      handle.classList.remove('active');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  },

  startResizeY2(e) {
    const handle = e.target;
    handle.classList.add('active');
    const startY = e.clientY;
    const controlsEl = handle.previousElementSibling;
    const inputEl = handle.nextElementSibling;
    const controlsH = controlsEl.offsetHeight;
    const inputH = inputEl.offsetHeight;
    const total = controlsH + inputH;

    const onMove = (ev) => {
      const delta = ev.clientY - startY;
      const newH = Math.max(30, Math.min(total - 40, controlsH + delta));
      controlsEl.style.height = newH + 'px';
      inputEl.style.height = (total - newH) + 'px';
    };
    const onUp = () => {
      handle.classList.remove('active');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  },

  startResize(e, side) {
    const handle = e.target;
    handle.classList.add('active');
    const startX = e.clientX;
    const prop = side === 'leftnav' ? '--leftnav-w' : side === 'sidebar' ? '--sidebar-w' : '--rightbar-w';
    const currentW = parseInt(getComputedStyle(document.documentElement).getPropertyValue(prop));
    const minW = side === 'leftnav' ? 32 : 180;
    const maxW = side === 'leftnav' ? 200 : 500;

    const onMove = (ev) => {
      const delta = side === 'rightbar' ? (startX - ev.clientX) : (ev.clientX - startX);
      const newW = Math.max(minW, Math.min(maxW, currentW + delta));
      document.documentElement.style.setProperty(prop, newW + 'px');
    };
    const onUp = () => {
      handle.classList.remove('active');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  },
};
