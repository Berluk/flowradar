/**
 * Shared chat message type used by BaseChatPanel and all wrapper components.
 *
 * Each panel maps its store-specific message shape to BaseChatMessage[]
 * in a computed property before passing to BaseChatPanel.
 */
export interface BaseChatMessage {
    /** Backend-assigned id — required to submit a rating. */
    id?: number | null
    role: 'user' | 'assistant'
    content: string
    /** Displayed as a small badge on assistant messages (e.g. "opus" / "sonnet"). */
    modelUsed?: string
    /**
     * Thumbs rating submitted by the user.
     * Defined (even if null) = show rating buttons.
     * Undefined = hide rating buttons.
     */
    userRating?: -1 | 1 | null
}
