import { NextRequest } from 'next/server';
import { control } from '@/lib/server/control';

export const runtime = 'nodejs';
export async function POST(request: NextRequest) {
  return control(request);
}
