// If the user is already logged in, send them straight to the dashboard.
(async () => {
  try {
    const res = await fetch('/auth/me');
    if (res.ok) {
      window.location.href = '/dashboard.html';
    }
  } catch (_) {
    // Not logged in — stay on the landing page
  }
})();
