// 使用原站的技能数据和选择器，保留搜索、语言、SP 和导出逻辑。
async () => {
    const root = document.querySelector('#app')
    const data = document.querySelector('link[rel="modulepreload"][href*="/char-data-"]')
    if (!root?._vnode || !data) throw Error('未找到排轴组件或角色数据')
    const styles = new Map()
    for (const squad of Object.values(await import(data.href))) {
        for (const character of squad.characters ?? []) {
            for (const style of character.styles ?? []) {
                if (style.forms?.length > 1 && style.skills?.length) {
                    styles.set(style.id, style.skills.map(skill => ({...skill, category: 'exclusive'})))
                }
            }
        }
    }
    if (!styles.size) throw Error('未找到多形态战斗服')

    // Vue 的生产版本只在根节点保留组件树。只查找本次点击所在的技能选择器。
    function findPicker(node, target) {
        if (!node || (node.el instanceof Element && !node.el.contains(target))) return
        if (node.component) {
            if (node.type.__name === 'SkillPicker') return node.component
            return findPicker(node.component.subTree, target)
        }
        if (Array.isArray(node.children)) {
            for (const child of node.children) {
                const picker = findPicker(child, target)
                if (picker) return picker
            }
        }
    }

    const watched = new WeakSet()
    root.addEventListener('click', event => {
        if (!event.target.closest('button')) return
        const picker = findPicker(root._vnode, event.target)
        const card = picker?.parent
        const skills = styles.get(card?.props.slot?.styleId)
        if (!skills) return
        // 原站按形态缓存分组，在菜单打开之前补齐当前组，不改技能的 owner。
        const group = picker.props.groups.find(g => g.key === 'exclusive')
        if (!group) return
        group.items = skills
        if (watched.has(card)) return
        watched.add(card)
        // 监听随行动格组件销毁。换人后按新战斗服查找，通用技能不改变形态。
        card.proxy.$watch(() => card.props.slot.skillId, id => {
            const slot = card.props.slot
            const owner = styles.get(slot.styleId)?.find(skill => skill.id === id)?.owner
            if (owner) slot.activeFormId = owner
        })
    }, true)
}
