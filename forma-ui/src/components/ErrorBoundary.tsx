import { Component, type ErrorInfo, type ReactNode } from 'react';
import { laddaOmVidGammalChunk, reportError } from '../lib/obs';

// B8-observability: fångar render-krascher i vy-trädet → rapporterar till servern
// (/clientlog) och visar ett vänligt svenskt fallback med fel-id, i st f en vit sida.
// Användaren ska aldrig se en stacktrace; driften ska alltid se felet.
interface Props {
  children: ReactNode;
}
interface State {
  hasError: boolean;
}

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    reportError('react.render', error, {});
    // componentStack hjälper diagnosen → skicka separat (utan att kasta).
    reportError('react.componentStack', info.componentStack ?? 'okänd', { level: 'info' });
    // En lazy-laddad vy som inte finns kvar efter en driftsättning landar HÄR (Suspense
    // kastar in i boundaryn, inte i window.onerror). Ladda om en gång och hämta ny
    // kod-karta i stället för att visa "Något gick fel" för en flik som bara är gammal.
    laddaOmVidGammalChunk(error);
  }

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-3 py-20 text-center">
          <p className="text-lg font-semibold text-ink">Något gick fel i appen.</p>
          <p className="max-w-md text-ink-2">
            Vi har loggat felet automatiskt. Ladda om sidan och försök igen — återkommer det,
            hör av dig till administratören.
          </p>
          <button
            onClick={() => location.reload()}
            className="rounded-lg bg-accent px-4 py-2 text-on-accent"
          >
            Ladda om
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
