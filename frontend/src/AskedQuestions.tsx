import { useEffect, useRef, useState } from 'react'
import { fetchAskedQuestionAnswer, fetchAskedQuestions } from './api'
import type { AskedQuestion, AskedQuestionAnswer } from './api'
import FaqAnswerView from './FaqAnswerView'

// The longest a question is written in the list; a longer one ends with "…" (the whole question is its tooltip,
// and shows above the answer once chosen). The select itself also cuts what does not fit its width.
const LONGEST_OPTION = 140

interface AskedQuestionsProps {
  isHidden: boolean
  // A new number after a member asked their own question, so the list is loaded again with it.
  refreshKey: number
}

function shortened(question: string): string {
  return question.length <= LONGEST_OPTION ? question : `${question.slice(0, LONGEST_OPTION).trimEnd()}…`
}

// "Questions others have asked" on the FAQ page, under the fixed questions: the questions members asked with
// "Ask your own question", newest first, in one select list as wide as the page. Choosing one shows its kept
// answer (no AI call). Nothing shows until a question has been asked.
function AskedQuestions({ isHidden, refreshKey }: AskedQuestionsProps) {
  const [questions, setQuestions] = useState<AskedQuestion[] | null>(null)
  // The refreshKey the list was last loaded for (a ref: changing it draws nothing).
  const loadedKey = useRef<number | null>(null)
  const [chosenId, setChosenId] = useState('')
  const [answers, setAnswers] = useState<Record<number, AskedQuestionAnswer>>({})
  const [isLoading, setIsLoading] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')

  useEffect(() => {
    if (isHidden || loadedKey.current === refreshKey) {
      return
    }
    loadedKey.current = refreshKey
    fetchAskedQuestions()
      .then(setQuestions)
      .catch(() => setQuestions([]))
  }, [isHidden, refreshKey])

  function choose(value: string) {
    setChosenId(value)
    setErrorMessage('')
    const questionId = Number(value)
    if (!value || answers[questionId]) {
      return
    }
    setIsLoading(true)
    fetchAskedQuestionAnswer(questionId)
      .then((answer) => setAnswers((earlier) => ({ ...earlier, [questionId]: answer })))
      .catch((error: Error) => setErrorMessage(error.message))
      .finally(() => setIsLoading(false))
  }

  if (!questions || questions.length === 0) {
    return null
  }
  const shownAnswer = chosenId ? answers[Number(chosenId)] : undefined

  return (
    <section className="asked-questions" aria-labelledby="asked-questions-heading">
      <h2 id="asked-questions-heading">Questions others have asked</h2>
      <label className="field-label" htmlFor="asked-question">
        Choose a question to see its answer
      </label>
      <select
        id="asked-question"
        className="faq-select asked-questions-select"
        value={chosenId}
        onChange={(event) => choose(event.target.value)}
      >
        <option value="">- Choose a question -</option>
        {questions.map((entry) => (
          <option key={entry.id} value={entry.id} title={entry.question}>
            {shortened(entry.question)}
          </option>
        ))}
      </select>
      <div aria-live="polite">
        {isLoading && <p className="faq-waiting">Loading the answer…</p>}
        {errorMessage && <p className="error">{errorMessage}</p>}
        {shownAnswer && !isLoading && (
          <FaqAnswerView question={shownAnswer.question} answer={shownAnswer.answer} references={shownAnswer.references} />
        )}
      </div>
    </section>
  )
}

export default AskedQuestions
