import { App, Button, Card, Form, Input } from 'antd'
import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError } from '../api'
import { useAuth } from '../auth'
import LayoutModeSwitch from '../components/LayoutModeSwitch'

export default function Login() {
  const { login, user } = useAuth()
  const navigate = useNavigate()
  const { message } = App.useApp()
  const [submitting, setSubmitting] = useState(false)
  const [form] = Form.useForm<{ username: string; password: string }>()
  // 密码提交失败后，密码框内按一次退格清空全部（重新输入时退格仍只删一个字符）
  const clearPasswordOnBackspace = useRef(false)

  // 清空密码；不在「提交失败后、尚未重新输入」状态时返回 false，交回默认退格行为
  const wipePassword = () => {
    if (!clearPasswordOnBackspace.current) return false
    clearPasswordOnBackspace.current = false
    form.setFieldValue('password', '')
    return true
  }

  if (user) {
    navigate('/dashboard', { replace: true })
  }

  const onFinish = async (values: { username: string; password: string }) => {
    setSubmitting(true)
    try {
      await login(values.username, values.password)
      navigate('/dashboard', { replace: true })
    } catch (error) {
      message.error(error instanceof Error ? error.message : '登录失败')
      if (error instanceof ApiError && error.status === 401) {
        clearPasswordOnBackspace.current = true
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: '#f0f2f5',
      }}
    >
      <Card title="水上器材租赁管理系统" style={{ width: 360 }}>
        <Form form={form} layout="vertical" onFinish={onFinish}>
          <Form.Item
            label="用户名"
            name="username"
            rules={[{ required: true, message: '请输入用户名' }]}
          >
            <Input autoComplete="username" />
          </Form.Item>
          <Form.Item
            label="密码"
            name="password"
            rules={[{ required: true, message: '请输入密码' }]}
          >
            <Input.Password
              autoComplete="current-password"
              onChange={() => {
                clearPasswordOnBackspace.current = false
              }}
              onKeyDown={(e) => {
                if (e.key === 'Backspace' && wipePassword()) e.preventDefault()
              }}
              onBeforeInput={(e) => {
                if (
                  (e.nativeEvent as InputEvent).inputType === 'deleteContentBackward' &&
                  wipePassword()
                ) {
                  e.preventDefault()
                }
              }}
            />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting}>
            登录
          </Button>
          <LayoutModeSwitch block style={{ marginTop: 12 }} />
        </Form>
      </Card>
    </div>
  )
}
