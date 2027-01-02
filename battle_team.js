// HBR Axle Tool v2. 读写当前标签页，使用网站自己的 Pinia 操作和持久化。
(slots, expectedTeam, approved) => {
    const stores = document.querySelector('#app')?.__vue_app__?.config.globalProperties.$pinia?._s
    const team = stores?.get('hbr-v2-team')
    const axle = stores?.get('hbr-v2-axle')
    const id = stores?.get('hbr-v2-ui')?.activeTeamTab
    const old = team?.teams[id]?.slots
    if (!id || old?.length !== 6 || !team.setSlot || !axle?.purgeRemovedStyle)
        return {error: '网页配队接口不可用，请刷新排轴网站'}
    if (!slots) return {id}
    if (id !== expectedTeam) return {error: '当前队伍已切换，请重新读取'}

    const remaining = new Set(slots.map(s => s.styleId))
    const chars = new Set(slots.map(s => s.styleId.slice(0, s.styleId.lastIndexOf(':'))))
    const removed = new Set(old.map(s => s.styleId).filter(s => s && !remaining.has(s)))
    const impact = {actions: 0, states: 0, targets: 0}
    if (removed.size) {
        for (const item of axle.items) {
            if (item.kind !== 'turn') continue
            for (const phase of item.phases) {
                for (const cell of [...phase.front, ...phase.back]) {
                    if (cell.teamId !== id) continue
                    if (removed.has(cell.styleId)) impact.actions++
                    else if (cell.target && !['cancer-left','cancer-middle','cancer-right'].includes(cell.target)
                             && !chars.has(cell.target)) impact.targets++
                }
                impact.states += phase.states.filter(s => s.teamId === id && removed.has(s.styleId)).length
            }
        }
    }
    if (Object.values(impact).some(Boolean) && !approved) return {impact}

    // 先完成整队替换再清理，避免把仅换位的角色判为离队。
    const patches = slots.map((slot, i) => {
        const prior = old.find(s => s.styleId === slot.styleId)
        const support = slot.support && {...slot.support,
            crucial: prior?.support?.styleId === slot.support.styleId && !!prior.support.crucial}
        return {...slot, support, passives: prior?.passives || []}
    })
    patches.forEach((patch, i) => team.setSlot(id, i, patch))
    for (const style of removed) axle.purgeRemovedStyle(id, style, chars)
    return {id}
}
