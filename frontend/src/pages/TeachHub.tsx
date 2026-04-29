import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Button,
  Card,
  Drawer,
  Empty,
  Form,
  Input,
  List,
  Modal,
  Rate,
  Select,
  Space,
  Statistic,
  Tabs,
  Tag,
  Typography,
  Upload,
  message,
} from 'antd'
import type { UploadFile } from 'antd/es/upload/interface'
import {
  CloudDownloadOutlined,
  CloudUploadOutlined,
  FileMarkdownOutlined,
  SearchOutlined,
  StarOutlined,
} from '@ant-design/icons'
import {
  createTeachHubSkill,
  commentTeachHubSkill,
  getTeachHubSkill,
  getTeachHubSkills,
  rateTeachHubSkill,
  updateTeachHubSkill,
  uploadTeachHubJson,
  uploadTeachHubMarkdown,
  type TeachHubSkill,
  type TeachHubSkillDetail,
} from '../api'

const splitTags = (value?: string) =>
  (value || '')
    .split(',')
    .map((tag) => tag.trim())
    .filter(Boolean)
const joinTags = (value?: string[]) => (value || []).join(', ')

const fileFromUpload = (file?: UploadFile) => file?.originFileObj as File | undefined
const getFileList = (e: { fileList?: UploadFile[] }) => e.fileList

export default function TeachHub({ audience = 'teacher' }: { audience?: 'teacher' | 'student' }) {
  const navigate = useNavigate()
  const isStudentView = audience === 'student'
  const [skills, setSkills] = useState<TeachHubSkill[]>([])
  const [loading, setLoading] = useState(false)
  const [query, setQuery] = useState('')
  const [tag, setTag] = useState<string | undefined>()
  const [uploadOpen, setUploadOpen] = useState(false)
  const [editOpen, setEditOpen] = useState(false)
  const [detailOpen, setDetailOpen] = useState(false)
  const [detail, setDetail] = useState<TeachHubSkillDetail | null>(null)
  const [saving, setSaving] = useState(false)
  const [commentSaving, setCommentSaving] = useState(false)
  const [editSaving, setEditSaving] = useState(false)
  const [rating, setRating] = useState(0)
  const [inlineForm] = Form.useForm()
  const [jsonForm] = Form.useForm()
  const [markdownForm] = Form.useForm()
  const [commentForm] = Form.useForm()
  const [editForm] = Form.useForm()

  const fetchSkills = () => {
    setLoading(true)
    getTeachHubSkills({ query, tag })
      .then((res) => setSkills(res.data))
      .catch(() => message.error('Teach Hub 加载失败'))
      .finally(() => setLoading(false))
  }

  useEffect(fetchSkills, [])

  const tagOptions = useMemo(() => {
    const values = new Set<string>()
    skills.forEach((skill) => skill.tags.forEach((item) => values.add(item)))
    return Array.from(values).map((item) => ({ label: item, value: item }))
  }, [skills])

  const openDetail = async (skill: TeachHubSkill) => {
    setDetailOpen(true)
    setDetail(null)
    setRating(0)
    commentForm.resetFields()
    try {
      const res = await getTeachHubSkill(skill.slug)
      setRating(res.data.viewer_rating || 0)
      setDetail(res.data)
    } catch {
      message.error('Skill 详情加载失败')
      setDetailOpen(false)
    }
  }

  const afterUpload = (skill: TeachHubSkillDetail) => {
    message.success('上传成功')
    setUploadOpen(false)
    inlineForm.resetFields()
    jsonForm.resetFields()
    markdownForm.resetFields()
    fetchSkills()
    openDetail(skill)
  }

  const submitInline = async () => {
    const values = await inlineForm.validateFields()
    setSaving(true)
    try {
      const res = await createTeachHubSkill({
        ...values,
        tags: splitTags(values.tags),
        version: values.version || '1.0.0',
      })
      afterUpload(res.data)
    } catch {
      message.error('上传失败')
    } finally {
      setSaving(false)
    }
  }

  const submitJson = async () => {
    const values = await jsonForm.validateFields()
    const file = fileFromUpload(values.file?.[0])
    if (!file) return
    setSaving(true)
    try {
      const res = await uploadTeachHubJson(file)
      afterUpload(res.data)
    } catch {
      message.error('JSON 上传失败')
    } finally {
      setSaving(false)
    }
  }

  const submitMarkdown = async () => {
    const values = await markdownForm.validateFields()
    const file = fileFromUpload(values.file?.[0])
    if (!file) return
    setSaving(true)
    try {
      const res = await uploadTeachHubMarkdown({
        ...values,
        version: values.version || '1.0.0',
        file,
      })
      afterUpload(res.data)
    } catch {
      message.error('Markdown 上传失败')
    } finally {
      setSaving(false)
    }
  }

  const handleRateChange = async (value: number) => {
    if (!detail || !value) return
    setRating(value)
    try {
      const res = await rateTeachHubSkill(detail.slug, { score: value })
      setDetail({ ...detail, ...res.data })
      fetchSkills()
      message.success('评分已提交')
    } catch (err: any) {
      message.error(err?.response?.status === 401 ? '请先登录后再评分' : '评分失败')
    }
  }

  const submitComment = async () => {
    if (!detail) return
    const values = await commentForm.validateFields()
    setCommentSaving(true)
    try {
      await commentTeachHubSkill(detail.slug, values)
      const res = await getTeachHubSkill(detail.slug)
      setDetail(res.data)
      setRating(res.data.viewer_rating || rating)
      commentForm.resetFields()
      message.success('评论已发布')
    } catch (err: any) {
      message.error(err?.response?.status === 401 ? '请先登录后再评论' : '评论失败')
    } finally {
      setCommentSaving(false)
    }
  }

  const openEdit = () => {
    if (!detail?.can_edit) return
    editForm.setFieldsValue({
      name: detail.name,
      summary: detail.summary,
      author: detail.author,
      uploader_name: detail.uploader_name,
      version: detail.latest_version,
      tags: joinTags(detail.tags),
      skill_md: detail.skill_md,
    })
    setEditOpen(true)
  }

  const submitEdit = async () => {
    if (!detail) return
    const values = await editForm.validateFields()
    setEditSaving(true)
    try {
      const res = await updateTeachHubSkill(detail.slug, {
        ...values,
        tags: splitTags(values.tags),
        version: values.version || '1.0.0',
      })
      setDetail(res.data)
      fetchSkills()
      setEditOpen(false)
      message.success('Skill 已更新')
    } catch (err: any) {
      message.error(err?.response?.status === 403 ? '只有发布者本人可以编辑' : '更新失败')
    } finally {
      setEditSaving(false)
    }
  }

  const downloadJson = (slug: string) => {
    window.open(`/api/teach-hub/skills/${slug}/download`, '_blank')
  }

  const uploadItems = [
    {
      key: 'inline',
      label: '内联 Markdown',
      children: (
        <Form form={inlineForm} layout="vertical" initialValues={{ version: '1.0.0' }}>
          <SkillMetaFields />
          <Form.Item name="skill_md" label="Markdown" rules={[{ required: true, message: '请输入 Markdown 内容' }]}>
            <Input.TextArea rows={10} placeholder="粘贴 SKILL.md 内容" />
          </Form.Item>
          <Button type="primary" icon={<CloudUploadOutlined />} loading={saving} onClick={submitInline}>
            上传
          </Button>
        </Form>
      ),
    },
    {
      key: 'markdown',
      label: 'SKILL.md 文件',
      children: (
        <Form form={markdownForm} layout="vertical" initialValues={{ version: '1.0.0' }}>
          <SkillMetaFields />
          <Form.Item name="file" label="SKILL.md" valuePropName="fileList" getValueFromEvent={getFileList} rules={[{ required: true, message: '请选择 Markdown 文件' }]}>
            <Upload beforeUpload={() => false} maxCount={1} accept=".md,text/markdown">
              <Button icon={<FileMarkdownOutlined />}>选择文件</Button>
            </Upload>
          </Form.Item>
          <Button type="primary" icon={<CloudUploadOutlined />} loading={saving} onClick={submitMarkdown}>
            上传
          </Button>
        </Form>
      ),
    },
    {
      key: 'json',
      label: 'JSON 文件',
      children: (
        <Form form={jsonForm} layout="vertical">
          <Form.Item name="file" label="Skill JSON" valuePropName="fileList" getValueFromEvent={getFileList} rules={[{ required: true, message: '请选择 JSON 文件' }]}>
            <Upload beforeUpload={() => false} maxCount={1} accept=".json,application/json">
              <Button icon={<CloudUploadOutlined />}>选择文件</Button>
            </Upload>
          </Form.Item>
          <Button type="primary" icon={<CloudUploadOutlined />} loading={saving} onClick={submitJson}>
            上传
          </Button>
        </Form>
      ),
    },
  ]

  return (
    <div style={isStudentView ? { minHeight: '100vh', background: '#f5f7fa', padding: 16 } : undefined}>
      <div style={{ maxWidth: 1180, margin: '0 auto', padding: isStudentView ? 8 : 0 }}>
        <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 16 }} align="start">
          <div>
            <Typography.Title level={4} style={{ margin: 0 }}>
              Teach Hub
            </Typography.Title>
            <Typography.Text type="secondary">
              {isStudentView ? '课程社区 · 浏览、评分、评论可复用 Skill 包' : '教育 Skill 包目录'}
            </Typography.Text>
          </div>
          <Space>
            {isStudentView && (
              <Button onClick={() => navigate('/student')}>
                返回对话
              </Button>
            )}
            <Button type="primary" icon={<CloudUploadOutlined />} onClick={() => setUploadOpen(true)}>
              上传 Skill
            </Button>
          </Space>
        </Space>

        <Space style={{ marginBottom: 16 }} wrap>
          <Input
            allowClear
            prefix={<SearchOutlined style={{ color: '#bbb' }} />}
            placeholder="搜索名称、简介、作者或标签"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onPressEnter={fetchSkills}
            style={{ width: 280 }}
          />
          <Select
            allowClear
            placeholder="标签"
            value={tag}
            options={tagOptions}
            onChange={setTag}
            style={{ width: 180 }}
          />
          <Button onClick={fetchSkills}>筛选</Button>
        </Space>

        <List
          loading={loading}
          dataSource={skills}
          locale={{ emptyText: <Empty description="暂无 Skill 包" /> }}
          grid={{ gutter: 12, xs: 1, sm: 1, md: 2, lg: 2, xl: 3, xxl: 3 }}
          renderItem={(skill) => (
            <List.Item>
              <Card
                size="small"
                hoverable
                onClick={() => openDetail(skill)}
                title={<Typography.Text strong>{skill.name}</Typography.Text>}
                extra={<Tag color="blue">{skill.latest_version}</Tag>}
                style={{ height: 210 }}
              >
                <Typography.Paragraph ellipsis={{ rows: 2 }} style={{ minHeight: 44, marginBottom: 10 }}>
                  {skill.summary || '暂无简介'}
                </Typography.Paragraph>
                <Space size={[4, 4]} wrap style={{ minHeight: 28 }}>
                  {skill.tags.slice(0, 4).map((item) => (
                    <Tag key={item} style={{ margin: 0 }}>{item}</Tag>
                  ))}
                </Space>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 14 }}>
                  <Statistic title="评分" value={skill.average_rating || 0} prefix={<StarOutlined />} precision={1} valueStyle={{ fontSize: 16 }} />
                  <Statistic title="下载" value={skill.downloads} prefix={<CloudDownloadOutlined />} valueStyle={{ fontSize: 16 }} />
                </div>
              </Card>
            </List.Item>
          )}
        />

        <Modal
          title="上传 Skill"
          open={uploadOpen}
          onCancel={() => setUploadOpen(false)}
          footer={null}
          width={760}
          destroyOnClose
        >
          <Tabs items={uploadItems} />
        </Modal>

        <Drawer
          title={detail?.name || 'Skill 详情'}
          open={detailOpen}
          onClose={() => setDetailOpen(false)}
          width={720}
          extra={detail && (
            <Space>
              {detail.can_edit && (
                <Button onClick={openEdit}>
                  编辑
                </Button>
              )}
              <Button icon={<FileMarkdownOutlined />} onClick={() => window.open(`/api/teach-hub/skills/${detail.slug}/skill.md`, '_blank')}>
                SKILL.md
              </Button>
              <Button type="primary" icon={<CloudDownloadOutlined />} onClick={() => downloadJson(detail.slug)}>
                JSON
              </Button>
            </Space>
          )}
        >
          {detail ? (
            <Space direction="vertical" size={16} style={{ width: '100%' }}>
              <Space wrap>
                <Tag color="blue">{detail.latest_version}</Tag>
                {detail.author && <Tag>{detail.author}</Tag>}
                {detail.tags.map((item) => <Tag key={item}>{item}</Tag>)}
              </Space>
              <Typography.Paragraph>{detail.summary || '暂无简介'}</Typography.Paragraph>
              <Space>
                <Statistic title="平均评分" value={detail.average_rating || 0} precision={1} />
                <Statistic title="评分数" value={detail.rating_count} />
                <Statistic title="下载次数" value={detail.downloads} />
              </Space>
              <Rate value={rating} onChange={handleRateChange} />
              <Card size="small" title={`评论 (${detail.comments.length})`}>
                <Space direction="vertical" size={16} style={{ width: '100%' }}>
                  <Form form={commentForm} layout="vertical">
                    <Form.Item
                      name="content"
                      label="发表评论"
                      rules={[{ required: true, message: '请输入评论内容' }]}
                    >
                      <Input.TextArea rows={3} placeholder="写下你对这个 Skill 的看法" />
                    </Form.Item>
                  </Form>
                  <Button type="primary" loading={commentSaving} onClick={submitComment}>
                    发布评论
                  </Button>
                  <List
                    dataSource={detail.comments}
                    locale={{ emptyText: <Empty description="还没有评论" /> }}
                    renderItem={(comment, index) => (
                      <List.Item>
                        <Space direction="vertical" size={4} style={{ width: '100%' }}>
                          <Typography.Text type="secondary">
                            #{index + 1}
                            {comment.author_name ? ` · ${comment.author_name}` : ''}
                          </Typography.Text>
                          <Typography.Paragraph style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
                            {comment.content}
                          </Typography.Paragraph>
                        </Space>
                      </List.Item>
                    )}
                  />
                </Space>
              </Card>
            </Space>
          ) : (
            <Empty description="加载中" />
          )}
        </Drawer>

        <Modal
          title="编辑 Skill"
          open={editOpen}
          onCancel={() => setEditOpen(false)}
          onOk={submitEdit}
          confirmLoading={editSaving}
          width={760}
          destroyOnClose
        >
          <Form form={editForm} layout="vertical">
            <SkillMetaFields />
            <Form.Item name="skill_md" label="Markdown" rules={[{ required: true, message: '请输入 Markdown 内容' }]}>
              <Input.TextArea rows={12} placeholder="编辑 SKILL.md 内容" />
            </Form.Item>
          </Form>
        </Modal>
      </div>
    </div>
  )
}

function SkillMetaFields() {
  return (
    <>
      <Form.Item name="name" label="名称" rules={[{ required: true, message: '请输入名称' }]}>
        <Input placeholder="例：Virtual Memory Walkthrough" />
      </Form.Item>
      <Form.Item name="summary" label="简介">
        <Input.TextArea rows={2} placeholder="一句话说明 Skill 的用途" />
      </Form.Item>
      <Space style={{ width: '100%' }} align="start">
        <Form.Item name="author" label="作者" style={{ flex: 1 }}>
          <Input />
        </Form.Item>
        <Form.Item name="uploader_name" label="上传者" style={{ flex: 1 }}>
          <Input />
        </Form.Item>
        <Form.Item name="version" label="版本" style={{ width: 120 }}>
          <Input placeholder="1.0.0" />
        </Form.Item>
      </Space>
      <Form.Item name="tags" label="标签">
        <Input placeholder="os, memory, scheduling" />
      </Form.Item>
    </>
  )
}
