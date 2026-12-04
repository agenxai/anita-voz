import { NextRequest } from 'next/server';
import { control } from '@/lib/server/control';

export const runtime = 'nodejs';
export async function POST(
  request: NextRequest,
  context: { params: Promise<{ id: string; action: string }> }
) {
  const { id, action } = await context.params;
  return control(request, id, action);
}
