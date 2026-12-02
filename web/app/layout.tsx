import type { Metadata } from 'next';
import localFont from 'next/font/local';
import '@/styles/globals.css';

const mono = localFont({
  src: '../fonts/CommitMono-400-Regular.otf',
  variable: '--font-commit-mono',
  display: 'swap',
});
export const metadata: Metadata = {
  title: 'Anita · Conversación',
  description: 'Laboratorio local de voz con Anita',
};
export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="es" className={mono.variable}>
      <body>{children}</body>
    </html>
  );
}
