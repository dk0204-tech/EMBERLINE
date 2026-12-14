/**
 * Dedicated Web Worker for browser-local text generation.
 *
 * `@huggingface/transformers` (and ONNX Runtime Web) is loaded with a dynamic
 * import so it is only fetched when a user selects the local model. Model
 * weights come from the Hugging Face hub and are cached by the library.
 */
import { createLocalEngine } from './engine';
import type { LocalRunner } from './engine';
import {
  LOCAL_MODEL_DTYPES,
  detectWebGPU,
  isModelCached,
} from './model-config';
import type { DownloadProgress, LocalDevice, LocalModelSpec, WorkerInMessage } from './types';

interface TextGenerator {
  (input: unknown, options: Record<string, unknown>): Promise<unknown>;
  tokenizer: unknown;
  dispose?: () => Promise<void> | void;
}

interface InterruptableCriteria {
  interrupt: () => void;
}

interface TransformersModule {
  pipeline: (
    task: string,
    model: string,
    options: Record<string, unknown>,
  ) => Promise<unknown>;
  TextStreamer: new (
    tokenizer: unknown,
    options: {
      skip_prompt?: boolean;
      skip_special_tokens?: boolean;
      callback_function?: (text: string) => void;
    },
  ) => unknown;
  InterruptableStoppingCriteria?: new () => InterruptableCriteria;
  env: Record<string, unknown> & {
    allowLocalModels?: boolean;
    useBrowserCache?: boolean;
  };
}

const scope = self as unknown as {
  postMessage: (message: unknown) => void;
  addEventListener: (type: 'message', listener: (event: MessageEvent) => void) => void;
};

const emit = (message: unknown) => scope.postMessage(message);

let transformers: TransformersModule | null = null;

async function loadTransformers(): Promise<TransformersModule> {
  if (transformers) return transformers;
  const library = (await import('@huggingface/transformers')) as unknown as TransformersModule;
  library.env.allowLocalModels = false;
  library.env.useBrowserCache = true;
  transformers = library;
  return library;
}

function extractText(output: unknown): string {
  const first = Array.isArray(output) ? (output[0] as { generated_text?: unknown } | undefined) : undefined;
  const generated = first?.generated_text;
  if (typeof generated === 'string') return generated;
  if (Array.isArray(generated)) {
    const last = generated[generated.length - 1] as { content?: unknown } | undefined;
    if (last && typeof last.content === 'string') return last.content;
  }
  return '';
}

async function loadRunner(config: {
  device: LocalDevice;
  dtype: string;
  model?: LocalModelSpec;
  onProgress: (progress: DownloadProgress) => void;
}): Promise<LocalRunner> {
  if (!config.model) throw new Error('No local model revision was provided.');
  const library = await loadTransformers();
  const generator = (await library.pipeline('text-generation', config.model.repo, {
    device: config.device,
    dtype: config.dtype,
    ...(config.model.revision ? { revision: config.model.revision } : {}),
    progress_callback: (report: DownloadProgress) => config.onProgress(report),
  })) as TextGenerator;

  return {
    device: config.device,
    modelKey: `${config.model.repo}@${config.model.revision}#${config.model.quantization}`,
    async generate(messages, options) {
      let streamed = '';
      const stopCriteria = library.InterruptableStoppingCriteria
        ? new library.InterruptableStoppingCriteria()
        : null;
      options.token.onCancel = () => stopCriteria?.interrupt();

      const streamer = new library.TextStreamer(generator.tokenizer, {
        skip_prompt: true,
        skip_special_tokens: true,
        callback_function: (text: string) => {
          if (options.token.cancelled || !text) return;
          streamed += text;
          options.onToken(text);
        },
      });

      // A chat array makes the pipeline apply the model's chat template when one
      // exists. Base models without a template need a plain text prompt, otherwise
      // transformers.js throws "tokenizer.chat_template is not set".
      const tokenizer = (generator.tokenizer ?? null) as { chat_template?: unknown } | null;
      const hasChatTemplate = Boolean(tokenizer?.chat_template);
      const input = hasChatTemplate
        ? messages
        : messages
            .map((turn) => {
              if (turn.role === 'assistant') return `Assistant: ${turn.content}`;
              if (turn.role === 'system') return turn.content;
              return `User: ${turn.content}`;
            })
            .join('\n') + '\nAssistant:';
      const output = await generator(input, {
        max_new_tokens: options.maxNewTokens,
        do_sample: options.temperature > 0,
        temperature: Math.max(options.temperature, 0.01),
        top_p: 0.9,
        top_k: 40,
        repetition_penalty: 1.15,
        no_repeat_ngram_size: 3,
        streamer,
        ...(stopCriteria ? { stopping_criteria: [stopCriteria] } : {}),
      });

      if (streamed) return streamed;
      return extractText(output);
    },
    async dispose() {
      await generator.dispose?.();
    },
  };
}

const engine = createLocalEngine({
  emit,
  detectWebGPU,
  isCached: isModelCached,
  loadRunner,
  dtypes: LOCAL_MODEL_DTYPES,
});

scope.addEventListener('message', (event: MessageEvent) => {
  engine.handle(event.data as WorkerInMessage);
});
