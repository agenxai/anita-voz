import { NextRequest } from 'next/server';
import { control } from '@/lib/server/control';

export const runtime = 'nodejs';
export async function GET(request: NextRequest, context: { params: Promise<{ id: string }> }) {
  return control(request, (await context.params).id);
}
