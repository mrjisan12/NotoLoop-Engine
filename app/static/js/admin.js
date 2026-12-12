(() => {
  const toggle = document.querySelector('[data-toggle-sidebar]');
  const sidebar = document.querySelector('#sidebar');
  const workspace = document.querySelector('.workspace');
  const desktop = window.matchMedia('(min-width: 851px)');
  const storage = {
    get(key) { try { return localStorage.getItem(key); } catch { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); } catch { /* Optional preference. */ } }
  };
  const collapseButton = document.querySelector('[data-collapse-sidebar]');
  const setCollapsed = (collapsed, remember = true) => {
    document.documentElement.classList.toggle('sidebar-collapsed', collapsed);
    const label = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
    collapseButton?.setAttribute('aria-expanded', String(!collapsed));
    collapseButton?.setAttribute('aria-label', label);
    collapseButton?.setAttribute('title', label);
    if (remember) storage.set('notoloop:sidebar-collapsed', String(collapsed));
  };
  if (sidebar) setCollapsed(storage.get('notoloop:sidebar-collapsed') === 'true', false);
  collapseButton?.addEventListener('click', () => {
    setCollapsed(!document.documentElement.classList.contains('sidebar-collapsed'));
  });
  const close = (restoreFocus = true) => {
    const wasOpen = document.body.classList.contains('sidebar-open');
    document.body.classList.remove('sidebar-open');
    if (workspace) workspace.inert = false;
    toggle?.setAttribute('aria-expanded', 'false');
    if (wasOpen && restoreFocus && !desktop.matches) toggle?.focus({ preventScroll: true });
  };
  toggle?.addEventListener('click', () => {
    if (document.body.classList.contains('sidebar-open')) close();
    else {
      document.body.classList.add('sidebar-open');
      if (workspace) workspace.inert = true;
      toggle.setAttribute('aria-expanded', 'true');
      sidebar?.querySelector('.sidebar-close')?.focus({ preventScroll: true });
    }
  });
  document.querySelectorAll('[data-close-sidebar]').forEach(button => {
    button.addEventListener('click', () => close());
  });
  desktop.addEventListener('change', () => close(false));
  sidebar?.querySelectorAll('a').forEach(link => {
    link.addEventListener('click', () => { if (!desktop.matches) close(false); });
  });
  const setupMenu = sidebar?.querySelector('.nav-group');
  if (setupMenu) {
    if (setupMenu.dataset.current === 'true' || storage.get('notoloop:setup-open') === 'true') {
      setupMenu.open = true;
    }
    setupMenu.addEventListener('toggle', () => storage.set('notoloop:setup-open', String(setupMenu.open)));
    setupMenu.querySelector('summary').addEventListener('click', event => {
      if (desktop.matches && document.documentElement.classList.contains('sidebar-collapsed')) {
        event.preventDefault();
        setCollapsed(false);
        setupMenu.open = true;
      }
    });
  }
  if (sidebar) requestAnimationFrame(() => {
    const current = sidebar.querySelector('[aria-current="page"]');
    if (current?.getClientRects().length) current.scrollIntoView({ block: 'nearest' });
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') close();
    if (event.key !== 'Tab' || desktop.matches || !document.body.classList.contains('sidebar-open')) return;
    const focusable = [...sidebar.querySelectorAll('a[href], summary, button:not([disabled])')]
      .filter(element => element.getClientRects().length);
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault(); last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault(); first?.focus();
    }
  });
  const confirmModal = document.querySelector('#confirm-modal');
  const confirmTitle = confirmModal?.querySelector('#confirm-modal-title');
  const confirmMessage = confirmModal?.querySelector('#confirm-modal-message');
  const confirmAccept = confirmModal?.querySelector('[data-confirm-accept]');
  let pendingConfirmForm = null;
  let lastConfirmTrigger = null;

  const closeConfirmModal = () => {
    if (!confirmModal) return;
    confirmModal.hidden = true;
    pendingConfirmForm = null;
    lastConfirmTrigger?.focus?.({ preventScroll: true });
    lastConfirmTrigger = null;
  };

  confirmModal?.querySelectorAll('[data-confirm-cancel]').forEach(el => {
    el.addEventListener('click', closeConfirmModal);
  });

  confirmAccept?.addEventListener('click', () => {
    if (!pendingConfirmForm) return;
    const formToSubmit = pendingConfirmForm;
    formToSubmit.dataset.confirmed = '1';
    closeConfirmModal();
    formToSubmit.submit();
  });

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && confirmModal && !confirmModal.hidden) {
      closeConfirmModal();
    }
  });

  document.querySelectorAll('form[data-confirm]').forEach(form => {
    form.addEventListener('submit', event => {
      if (form.dataset.confirmed === '1') {
        delete form.dataset.confirmed;
        return;
      }
      if (!confirmModal || !confirmMessage || !confirmAccept) {
        if (!window.confirm(form.dataset.confirm)) event.preventDefault();
        return;
      }
      event.preventDefault();
      pendingConfirmForm = form;
      lastConfirmTrigger = document.activeElement;
      if (confirmTitle) confirmTitle.textContent = form.dataset.confirmTitle || 'Confirm Action';
      confirmMessage.textContent = form.dataset.confirm;
      const isDanger = form.dataset.confirmVariant === 'danger';
      confirmAccept.className = `button button-small ${isDanger ? 'button-danger' : 'button-primary'}`;
      confirmAccept.textContent = form.dataset.confirmLabel || 'Confirm';
      confirmModal.hidden = false;
      confirmAccept.focus({ preventScroll: true });
    });
  });
  document.querySelectorAll('[data-select-all]').forEach(button => {
    button.addEventListener('click', () => {
      const boxes = [...button.closest('form').querySelectorAll('input[type="checkbox"]')]
        .filter(input => input.name === button.dataset.selectAll && !input.disabled);
      const shouldCheck = !boxes.every(input => input.checked);
      boxes.forEach(input => { input.checked = shouldCheck; });
      button.textContent = shouldCheck ? 'Deselect all' : 'Select all';
    });
  });
  document.querySelectorAll('[data-photo-upload]').forEach(input => {
    const field = input.closest('.profile-photo-field');
    const preview = field.querySelector('[data-photo-preview]');
    const placeholder = field.querySelector('[data-photo-placeholder]');
    const savedURL = preview.getAttribute('src');
    let temporaryURL;
    input.addEventListener('change', () => {
      if (temporaryURL) URL.revokeObjectURL(temporaryURL);
      const file = input.files[0];
      temporaryURL = file ? URL.createObjectURL(file) : null;
      const source = temporaryURL || savedURL;
      if (source) preview.src = source;
      else preview.removeAttribute('src');
      preview.hidden = !source;
      placeholder.hidden = Boolean(source);
    });
    window.addEventListener('pagehide', () => {
      if (temporaryURL) URL.revokeObjectURL(temporaryURL);
    });
  });

  document.querySelectorAll('[data-paste-upload]').forEach(container => {
    const fileInput = container.querySelector('[data-photo-upload]');
    const dropzone = container.querySelector('[data-paste-dropzone]');
    const pasteBtn = container.querySelector('[data-paste-clipboard-btn]');
    const urlInput = container.querySelector('[data-logo-url-input]');
    const preview = container.querySelector('[data-photo-preview]');
    const placeholder = container.querySelector('[data-photo-placeholder]');
    const statusText = container.querySelector('[data-paste-status]');
    if (!fileInput || !preview || !placeholder) return;

    const assignFile = (file, sourceLabel) => {
      if (!file || !file.type.startsWith('image/')) return false;
      const dt = new DataTransfer();
      const normalizedFile = file.name
        ? file
        : new File([file], `pasted-logo.${(file.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`, { type: file.type });
      dt.items.add(normalizedFile);
      fileInput.files = dt.files;
      if (urlInput) urlInput.value = '';
      fileInput.dispatchEvent(new Event('change', { bubbles: true }));
      if (statusText) {
        statusText.textContent = `${sourceLabel}: ${normalizedFile.name} ready to upload.`;
      }
      return true;
    };

    const assignDataUri = async (dataUri, sourceLabel) => {
      try {
        const res = await fetch(dataUri);
        const blob = await res.blob();
        if (!blob.type.startsWith('image/')) return false;
        return assignFile(blob, sourceLabel);
      } catch {
        return false;
      }
    };

    const handlePaste = async event => {
      const items = [...(event.clipboardData?.items || [])];
      const imageItem = items.find(item => item.type.startsWith('image/'));
      if (imageItem) {
        event.preventDefault();
        const file = imageItem.getAsFile();
        if (file) assignFile(file, 'Pasted from clipboard');
        return;
      }
      const files = [...(event.clipboardData?.files || [])];
      const imageFile = files.find(f => f.type.startsWith('image/'));
      if (imageFile) {
        event.preventDefault();
        assignFile(imageFile, 'Pasted from clipboard');
        return;
      }
      const html = event.clipboardData?.getData('text/html') || '';
      const srcMatch = html.match(/<img[^>]+src=["']([^"']+)["']/i);
      if (srcMatch?.[1]) {
        event.preventDefault();
        const src = srcMatch[1];
        if (src.startsWith('data:image/')) {
          await assignDataUri(src, 'Pasted from clipboard');
        } else if (/^https?:\/\//i.test(src) && urlInput) {
          urlInput.value = src;
          urlInput.dispatchEvent(new Event('input', { bubbles: true }));
        }
      }
    };

    dropzone?.addEventListener('paste', handlePaste);
    urlInput?.addEventListener('paste', event => {
      const items = [...(event.clipboardData?.items || [])];
      if (items.some(item => item.type.startsWith('image/'))) {
        handlePaste(event);
      }
    });
    document.addEventListener('paste', event => {
      const tag = event.target?.tagName;
      if (tag === 'INPUT' && event.target !== urlInput && event.target.type !== 'file') return;
      if (tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (event.target === urlInput) return;
      handlePaste(event);
    });

    pasteBtn?.addEventListener('click', async () => {
      if (!navigator.clipboard?.read) {
        dropzone?.focus();
        if (statusText) statusText.textContent = 'Press Ctrl+V now to paste your copied image.';
        return;
      }
      try {
        const clipItems = await navigator.clipboard.read();
        for (const clipItem of clipItems) {
          const imgType = clipItem.types.find(t => t.startsWith('image/'));
          if (imgType) {
            const blob = await clipItem.getType(imgType);
            if (assignFile(blob, 'Pasted from clipboard')) return;
          }
        }
        if (statusText) {
          statusText.textContent = 'No image found in clipboard. Right-click an image and choose "Copy image" first.';
        }
      } catch {
        dropzone?.focus();
        if (statusText) statusText.textContent = 'Clipboard permission blocked — press Ctrl+V to paste instead.';
      }
    });

    if (dropzone) {
      ['dragenter', 'dragover'].forEach(evt => {
        dropzone.addEventListener(evt, e => {
          e.preventDefault();
          dropzone.classList.add('is-dragover');
        });
      });
      ['dragleave', 'drop'].forEach(evt => {
        dropzone.addEventListener(evt, e => {
          e.preventDefault();
          dropzone.classList.remove('is-dragover');
        });
      });
      dropzone.addEventListener('drop', e => {
        const file = [...(e.dataTransfer?.files || [])].find(f => f.type.startsWith('image/'));
        if (file) assignFile(file, 'Dropped file');
      });
    }

    urlInput?.addEventListener('input', () => {
      const raw = urlInput.value.trim();
      if (/^https?:\/\/.+/i.test(raw)) {
        fileInput.value = '';
        preview.src = raw;
        preview.hidden = false;
        placeholder.hidden = true;
        if (statusText) statusText.textContent = 'Previewing image URL — will be downloaded on Save.';
      }
    });
  });
  document.querySelectorAll('[data-searchable-select]').forEach(widget => {
    const input = widget.querySelector('[data-option-search]');
    const selectedId = widget.querySelector('[data-selected-id]');
    const menu = widget.querySelector('.select-menu');
    const list = widget.querySelector('[data-options]');
    const status = widget.querySelector('.select-status');
    const more = widget.querySelector('.select-more');
    let selectedLabel = input.value;
    let controller;
    let timer;
    let page = 1;
    let term = '';
    let active = -1;
    let requestNumber = 0;

    const closeMenu = () => {
      clearTimeout(timer);
      controller?.abort();
      requestNumber += 1;
      menu.hidden = true;
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
      input.value = selectedLabel;
    };
    const highlight = index => {
      const options = [...list.querySelectorAll('[role="option"]')];
      active = options.length ? Math.max(0, Math.min(index, options.length - 1)) : -1;
      options.forEach((option, i) => option.setAttribute('aria-selected', String(i === active)));
      if (active >= 0) {
        input.setAttribute('aria-activedescendant', options[active].id);
        options[active].scrollIntoView({ block: 'nearest' });
      } else input.removeAttribute('aria-activedescendant');
    };
    const load = async (nextPage = 1) => {
      controller?.abort();
      controller = new AbortController();
      const currentRequest = ++requestNumber;
      const query = term;
      menu.hidden = false;
      input.setAttribute('aria-expanded', 'true');
      if (nextPage === 1) {
        list.replaceChildren();
        active = -1;
        input.removeAttribute('aria-activedescendant');
      }
      status.textContent = 'Loading…';
      more.hidden = true;
      try {
        const url = new URL(widget.dataset.url, location.href);
        url.searchParams.set('q', query);
        url.searchParams.set('page', String(nextPage));
        const response = await fetch(url, {
          signal: controller.signal, headers: { Accept: 'application/json' }, cache: 'no-store'
        });
        if (!response.ok) throw new Error('Options unavailable');
        const data = await response.json();
        if (currentRequest !== requestNumber) return;
        data.results.forEach(record => {
          const option = document.createElement('li');
          option.id = `${list.id}_${record.id}`;
          option.setAttribute('role', 'option');
          option.setAttribute('aria-selected', 'false');
          option.textContent = record.text;
          option.addEventListener('mousedown', event => event.preventDefault());
          option.addEventListener('click', () => {
            selectedId.value = String(record.id);
            selectedLabel = record.text;
            closeMenu();
            input.focus();
          });
          list.append(option);
        });
        page = nextPage;
        more.hidden = !data.pagination.more;
        status.textContent = list.children.length ? '' : 'No active options found.';
      } catch (error) {
        if (error.name !== 'AbortError' && currentRequest === requestNumber) {
          status.textContent = 'Could not load options. Try searching again.';
        }
      }
    };
    const openMenu = () => {
      if (menu.hidden) { term = ''; load(); input.select(); }
    };
    input.addEventListener('focus', openMenu);
    input.addEventListener('click', openMenu);
    input.addEventListener('input', () => {
      term = input.value.trim();
      clearTimeout(timer);
      controller?.abort();
      requestNumber += 1;
      list.replaceChildren();
      more.hidden = true;
      active = -1;
      input.removeAttribute('aria-activedescendant');
      timer = setTimeout(() => load(), 250);
    });
    input.addEventListener('keydown', event => {
      if (event.key === 'Escape') { event.preventDefault(); closeMenu(); }
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (menu.hidden) { term = ''; load(); }
        else highlight(active + (event.key === 'ArrowDown' ? 1 : -1));
      }
      if (event.key === 'Enter' && !menu.hidden) {
        event.preventDefault();
        list.querySelectorAll('[role="option"]')[active >= 0 ? active : 0]?.click();
      }
    });
    widget.querySelector('[data-clear-selection]').addEventListener('click', () => {
      selectedId.value = '';
      selectedLabel = '';
      closeMenu();
      input.focus();
    });
    more.addEventListener('click', () => {
      input.focus();
      load(page + 1);
    });
    document.addEventListener('click', event => { if (!widget.contains(event.target)) closeMenu(); });
    widget.addEventListener('focusout', event => {
      if (!widget.contains(event.relatedTarget)) closeMenu();
    });
  });
})();
