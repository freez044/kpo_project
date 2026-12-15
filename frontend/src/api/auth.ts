import { request, sessionRequest, setAccessToken } from './client';
import type { AuthResult, ProfilePatch, RegisterInput, User } from './types';

async function startSession(path: '/auth/login' | '/auth/register', body: unknown): Promise<User> {
  const result = await sessionRequest<AuthResult>(path, body);
  setAccessToken(result.accessToken);
  return result.user;
}

export const register = (input: RegisterInput) => startSession('/auth/register', input);

export const login = (email: string, password: string) =>
  startSession('/auth/login', { email, password });

/** Выход на этом устройстве; на других устройствах сеанс остаётся. */
export async function logout(): Promise<void> {
  try {
    await sessionRequest<void>('/auth/logout');
  } finally {
    setAccessToken(null);
  }
}

export const updateProfile = (patch: ProfilePatch) =>
  request<User>('/me', { method: 'PATCH', body: patch });
