package com.gabstra.myworkoutassistant.shared.sets

import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import java.util.UUID

data class RestSet(
    override val id: UUID,
    val timeInSeconds: Int,
    val subCategory: SetSubCategory = SetSubCategory.WorkSet,
    override val shouldReapplyHistoryToSet: Boolean = false,
    override val note: String? = null,
    override val shortCue: String? = null,
    override val fullNote: String? = null
): Set(id, shouldReapplyHistoryToSet)
