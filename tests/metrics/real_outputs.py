"""Text that a real llama-server returned, copied from the reference tests unchanged.

Captured on Windows 11 with an RTX 3090 from llama.cpp release b12774 (`llama-server
--metrics`, 4 slots, SmolLM2-135M-Instruct Q4_K_M).
"""
# ruff: noqa: E501

METRICS_AFTER_ONE_REQUEST = (
    "# HELP llamacpp:prompt_tokens_total Number of prompt tokens processed, excluding cached tokens\n"
    "# TYPE llamacpp:prompt_tokens_total counter\n"
    "llamacpp:prompt_tokens_total 45\n"
    "# HELP llamacpp:prompt_tokens_cached_total Number of prompt tokens reused from the cache\n"
    "# TYPE llamacpp:prompt_tokens_cached_total counter\n"
    "llamacpp:prompt_tokens_cached_total 0\n"
    "# HELP llamacpp:prompt_seconds_total Total time spent processing prompts\n"
    "# TYPE llamacpp:prompt_seconds_total counter\n"
    "llamacpp:prompt_seconds_total 0.054603\n"
    "# HELP llamacpp:tokens_predicted_total Number of generation tokens processed\n"
    "# TYPE llamacpp:tokens_predicted_total counter\n"
    "llamacpp:tokens_predicted_total 5000\n"
    "# HELP llamacpp:tokens_predicted_seconds_total Total time spent generating tokens\n"
    "# TYPE llamacpp:tokens_predicted_seconds_total counter\n"
    "llamacpp:tokens_predicted_seconds_total 7.74454\n"
    "# HELP llamacpp:n_decode_total Total number of llama_decode() calls, excluding speculative decoding and multimodal decoding\n"
    "# TYPE llamacpp:n_decode_total counter\n"
    "llamacpp:n_decode_total 5000\n"
    "# HELP llamacpp:n_tokens_max Largest observed sequence length (prompt + generation)\n"
    "# TYPE llamacpp:n_tokens_max counter\n"
    "llamacpp:n_tokens_max 5044\n"
    "# HELP llamacpp:spec_decode_num_draft_tokens_total Speculative: Total draft tokens generated\n"
    "# TYPE llamacpp:spec_decode_num_draft_tokens_total counter\n"
    "llamacpp:spec_decode_num_draft_tokens_total 0\n"
    "# HELP llamacpp:spec_decode_num_accepted_tokens_total Speculative: Total draft tokens accepted by the target model\n"
    "# TYPE llamacpp:spec_decode_num_accepted_tokens_total counter\n"
    "llamacpp:spec_decode_num_accepted_tokens_total 0\n"
    "# HELP llamacpp:spec_decode_num_drafts_total Speculative: Total speculative decoding verification steps\n"
    "# TYPE llamacpp:spec_decode_num_drafts_total counter\n"
    "llamacpp:spec_decode_num_drafts_total 0\n"
    "# HELP llamacpp:prompt_tokens_seconds Average prompt throughput in tokens/s\n"
    "# TYPE llamacpp:prompt_tokens_seconds gauge\n"
    "llamacpp:prompt_tokens_seconds 0\n"
    "# HELP llamacpp:predicted_tokens_seconds Average generation throughput in tokens/s\n"
    "# TYPE llamacpp:predicted_tokens_seconds gauge\n"
    "llamacpp:predicted_tokens_seconds 0\n"
    "# HELP llamacpp:requests_processing Number of requests processing\n"
    "# TYPE llamacpp:requests_processing gauge\n"
    "llamacpp:requests_processing 0\n"
    "# HELP llamacpp:requests_deferred Number of requests deferred\n"
    "# TYPE llamacpp:requests_deferred gauge\n"
    "llamacpp:requests_deferred 0\n"
    "# HELP llamacpp:n_busy_slots_per_decode Average number of busy slots per llama_decode() call\n"
    "# TYPE llamacpp:n_busy_slots_per_decode gauge\n"
    "llamacpp:n_busy_slots_per_decode 1\n"
)

METRICS_BUSY = (
    "# HELP llamacpp:prompt_tokens_total Number of prompt tokens processed, excluding cached tokens\n"
    "# TYPE llamacpp:prompt_tokens_total counter\n"
    "llamacpp:prompt_tokens_total 197\n"
    "# HELP llamacpp:prompt_tokens_cached_total Number of prompt tokens reused from the cache\n"
    "# TYPE llamacpp:prompt_tokens_cached_total counter\n"
    "llamacpp:prompt_tokens_cached_total 24\n"
    "# HELP llamacpp:prompt_seconds_total Total time spent processing prompts\n"
    "# TYPE llamacpp:prompt_seconds_total counter\n"
    "llamacpp:prompt_seconds_total 0.150696\n"
    "# HELP llamacpp:tokens_predicted_total Number of generation tokens processed\n"
    "# TYPE llamacpp:tokens_predicted_total counter\n"
    "llamacpp:tokens_predicted_total 5000\n"
    "# HELP llamacpp:tokens_predicted_seconds_total Total time spent generating tokens\n"
    "# TYPE llamacpp:tokens_predicted_seconds_total counter\n"
    "llamacpp:tokens_predicted_seconds_total 7.74454\n"
    "# HELP llamacpp:n_decode_total Total number of llama_decode() calls, excluding speculative decoding and multimodal decoding\n"
    "# TYPE llamacpp:n_decode_total counter\n"
    "llamacpp:n_decode_total 5660\n"
    "# HELP llamacpp:n_tokens_max Largest observed sequence length (prompt + generation)\n"
    "# TYPE llamacpp:n_tokens_max counter\n"
    "llamacpp:n_tokens_max 5044\n"
    "# HELP llamacpp:spec_decode_num_draft_tokens_total Speculative: Total draft tokens generated\n"
    "# TYPE llamacpp:spec_decode_num_draft_tokens_total counter\n"
    "llamacpp:spec_decode_num_draft_tokens_total 0\n"
    "# HELP llamacpp:spec_decode_num_accepted_tokens_total Speculative: Total draft tokens accepted by the target model\n"
    "# TYPE llamacpp:spec_decode_num_accepted_tokens_total counter\n"
    "llamacpp:spec_decode_num_accepted_tokens_total 0\n"
    "# HELP llamacpp:spec_decode_num_drafts_total Speculative: Total speculative decoding verification steps\n"
    "# TYPE llamacpp:spec_decode_num_drafts_total counter\n"
    "llamacpp:spec_decode_num_drafts_total 0\n"
    "# HELP llamacpp:prompt_tokens_seconds Average prompt throughput in tokens/s\n"
    "# TYPE llamacpp:prompt_tokens_seconds gauge\n"
    "llamacpp:prompt_tokens_seconds 0\n"
    "# HELP llamacpp:predicted_tokens_seconds Average generation throughput in tokens/s\n"
    "# TYPE llamacpp:predicted_tokens_seconds gauge\n"
    "llamacpp:predicted_tokens_seconds 0\n"
    "# HELP llamacpp:requests_processing Number of requests processing\n"
    "# TYPE llamacpp:requests_processing gauge\n"
    "llamacpp:requests_processing 4\n"
    "# HELP llamacpp:requests_deferred Number of requests deferred\n"
    "# TYPE llamacpp:requests_deferred gauge\n"
    "llamacpp:requests_deferred 2\n"
    "# HELP llamacpp:n_busy_slots_per_decode Average number of busy slots per llama_decode() call\n"
    "# TYPE llamacpp:n_busy_slots_per_decode gauge\n"
    "llamacpp:n_busy_slots_per_decode 1.34947\n"
)

METRICS_DISABLED_BODY = (
    '{"error":{"code":501,"message":"This server does not support metrics endpoint. S'
    'tart it with `--metrics`","type":"not_supported_error"}}'
)

SLOTS_NEVER_USED = (
    '[{"id":0,"n_ctx":8192,"speculative":false,"is_processing":false},{"id":1,"n_ctx"'
    ':8192,"speculative":false,"is_processing":false},{"id":2,"n_ctx":8192,"speculati'
    've":false,"is_processing":false},{"id":3,"n_ctx":8192,"speculative":false,"is_pr'
    'ocessing":false}]'
)

SLOTS_BUSY = (
    '[{"id":0,"n_ctx":8192,"speculative":false,"is_processing":true,"id_task":5030,"n'
    '_prompt_tokens":719,"n_prompt_tokens_processed":20,"n_prompt_tokens_cache":24,"p'
    'arams":{"seed":4294967295,"temperature":0.800000011920929,"dynatemp_range":0.0,"'
    'dynatemp_exponent":1.0,"top_k":40,"top_p":0.949999988079071,"min_p":0.0500000007'
    '4505806,"top_n_sigma":-1.0,"xtc_probability":0.0,"xtc_threshold":0.1000000014901'
    '1612,"typical_p":1.0,"repeat_last_n":64,"repeat_penalty":1.0,"presence_penalty":'
    '0.0,"frequency_penalty":0.0,"dry_multiplier":0.0,"dry_base":1.75,"dry_allowed_le'
    'ngth":2,"dry_penalty_last_n":64,"mirostat":0,"mirostat_tau":5.0,"mirostat_eta":0'
    '.10000000149011612,"adaptive_target":-1.0,"adaptive_decay":0.8999999761581421,"m'
    'ax_tokens":1500,"n_predict":1500,"n_keep":0,"n_discard":0,"ignore_eos":true,"str'
    'eam":false,"n_probs":0,"min_keep":0,"chat_format":"peg-native","reasoning_format'
    '":"deepseek","reasoning_in_content":false,"generation_prompt":"<|im_start|>assis'
    'tant\\n","samplers":["penalties","dry","top_n_sigma","top_k","typ_p","top_p","min'
    '_p","xtc","temperature"],"speculative.types":"none","timings_per_token":false,"p'
    'ost_sampling_probs":false,"backend_sampling":false,"lora":[]},"next_token":[{"ha'
    's_next_token":true,"has_new_line":true,"n_remain":825,"n_decoded":675}]},{"id":1'
    ',"n_ctx":8192,"speculative":false,"is_processing":true,"id_task":5031,"n_prompt_'
    'tokens":719,"n_prompt_tokens_processed":44,"n_prompt_tokens_cache":0,"params":{"'
    'seed":4294967295,"temperature":0.800000011920929,"dynatemp_range":0.0,"dynatemp_'
    'exponent":1.0,"top_k":40,"top_p":0.949999988079071,"min_p":0.05000000074505806,"'
    'top_n_sigma":-1.0,"xtc_probability":0.0,"xtc_threshold":0.10000000149011612,"typ'
    'ical_p":1.0,"repeat_last_n":64,"repeat_penalty":1.0,"presence_penalty":0.0,"freq'
    'uency_penalty":0.0,"dry_multiplier":0.0,"dry_base":1.75,"dry_allowed_length":2,"'
    'dry_penalty_last_n":64,"mirostat":0,"mirostat_tau":5.0,"mirostat_eta":0.10000000'
    '149011612,"adaptive_target":-1.0,"adaptive_decay":0.8999999761581421,"max_tokens'
    '":1500,"n_predict":1500,"n_keep":0,"n_discard":0,"ignore_eos":true,"stream":fals'
    'e,"n_probs":0,"min_keep":0,"chat_format":"peg-native","reasoning_format":"deepse'
    'ek","reasoning_in_content":false,"generation_prompt":"<|im_start|>assistant\\n","'
    'samplers":["penalties","dry","top_n_sigma","top_k","typ_p","top_p","min_p","xtc"'
    ',"temperature"],"speculative.types":"none","timings_per_token":false,"post_sampl'
    'ing_probs":false,"backend_sampling":false,"lora":[]},"next_token":[{"has_next_to'
    'ken":true,"has_new_line":true,"n_remain":825,"n_decoded":675}]},{"id":2,"n_ctx":'
    '8192,"speculative":false,"is_processing":true,"id_task":5033,"n_prompt_tokens":7'
    '18,"n_prompt_tokens_processed":44,"n_prompt_tokens_cache":0,"params":{"seed":429'
    '4967295,"temperature":0.800000011920929,"dynatemp_range":0.0,"dynatemp_exponent"'
    ':1.0,"top_k":40,"top_p":0.949999988079071,"min_p":0.05000000074505806,"top_n_sig'
    'ma":-1.0,"xtc_probability":0.0,"xtc_threshold":0.10000000149011612,"typical_p":1'
    '.0,"repeat_last_n":64,"repeat_penalty":1.0,"presence_penalty":0.0,"frequency_pen'
    'alty":0.0,"dry_multiplier":0.0,"dry_base":1.75,"dry_allowed_length":2,"dry_penal'
    'ty_last_n":64,"mirostat":0,"mirostat_tau":5.0,"mirostat_eta":0.10000000149011612'
    ',"adaptive_target":-1.0,"adaptive_decay":0.8999999761581421,"max_tokens":1500,"n'
    '_predict":1500,"n_keep":0,"n_discard":0,"ignore_eos":true,"stream":false,"n_prob'
    's":0,"min_keep":0,"chat_format":"peg-native","reasoning_format":"deepseek","reas'
    'oning_in_content":false,"generation_prompt":"<|im_start|>assistant\\n","samplers"'
    ':["penalties","dry","top_n_sigma","top_k","typ_p","top_p","min_p","xtc","tempera'
    'ture"],"speculative.types":"none","timings_per_token":false,"post_sampling_probs'
    '":false,"backend_sampling":false,"lora":[]},"next_token":[{"has_next_token":true'
    ',"has_new_line":false,"n_remain":826,"n_decoded":674}]},{"id":3,"n_ctx":8192,"sp'
    'eculative":false,"is_processing":true,"id_task":5034,"n_prompt_tokens":718,"n_pr'
    'ompt_tokens_processed":44,"n_prompt_tokens_cache":0,"params":{"seed":4294967295,'
    '"temperature":0.800000011920929,"dynatemp_range":0.0,"dynatemp_exponent":1.0,"to'
    'p_k":40,"top_p":0.949999988079071,"min_p":0.05000000074505806,"top_n_sigma":-1.0'
    ',"xtc_probability":0.0,"xtc_threshold":0.10000000149011612,"typical_p":1.0,"repe'
    'at_last_n":64,"repeat_penalty":1.0,"presence_penalty":0.0,"frequency_penalty":0.'
    '0,"dry_multiplier":0.0,"dry_base":1.75,"dry_allowed_length":2,"dry_penalty_last_'
    'n":64,"mirostat":0,"mirostat_tau":5.0,"mirostat_eta":0.10000000149011612,"adapti'
    've_target":-1.0,"adaptive_decay":0.8999999761581421,"max_tokens":1500,"n_predict'
    '":1500,"n_keep":0,"n_discard":0,"ignore_eos":true,"stream":false,"n_probs":0,"mi'
    'n_keep":0,"chat_format":"peg-native","reasoning_format":"deepseek","reasoning_in'
    '_content":false,"generation_prompt":"<|im_start|>assistant\\n","samplers":["penal'
    'ties","dry","top_n_sigma","top_k","typ_p","top_p","min_p","xtc","temperature"],"'
    'speculative.types":"none","timings_per_token":false,"post_sampling_probs":false,'
    '"backend_sampling":false,"lora":[]},"next_token":[{"has_next_token":true,"has_ne'
    'w_line":true,"n_remain":826,"n_decoded":674}]}]'
)

SLOTS_AFTER_ONE_REQUEST = (
    '[{"id":0,"n_ctx":8192,"speculative":false,"is_processing":false,"id_task":2,"n_p'
    'rompt_tokens":5044,"n_prompt_tokens_processed":0,"n_prompt_tokens_cache":0,"para'
    'ms":{"seed":4294967295,"temperature":0.800000011920929,"dynatemp_range":0.0,"dyn'
    'atemp_exponent":1.0,"top_k":40,"top_p":0.949999988079071,"min_p":0.0500000007450'
    '5806,"top_n_sigma":-1.0,"xtc_probability":0.0,"xtc_threshold":0.1000000014901161'
    '2,"typical_p":1.0,"repeat_last_n":64,"repeat_penalty":1.0,"presence_penalty":0.0'
    ',"frequency_penalty":0.0,"dry_multiplier":0.0,"dry_base":1.75,"dry_allowed_lengt'
    'h":2,"dry_penalty_last_n":64,"mirostat":0,"mirostat_tau":5.0,"mirostat_eta":0.10'
    '000000149011612,"adaptive_target":-1.0,"adaptive_decay":0.8999999761581421,"max_'
    'tokens":5000,"n_predict":5000,"n_keep":0,"n_discard":0,"ignore_eos":true,"stream'
    '":false,"n_probs":0,"min_keep":0,"chat_format":"peg-native","reasoning_format":"'
    'deepseek","reasoning_in_content":false,"generation_prompt":"<|im_start|>assistan'
    't\\n","samplers":["penalties","dry","top_n_sigma","top_k","typ_p","top_p","min_p"'
    ',"xtc","temperature"],"speculative.types":"none","timings_per_token":false,"post'
    '_sampling_probs":false,"backend_sampling":false,"lora":[]},"next_token":[{"has_n'
    'ext_token":false,"has_new_line":false,"n_remain":-1,"n_decoded":0}]},{"id":1,"n_'
    'ctx":8192,"speculative":false,"is_processing":false},{"id":2,"n_ctx":8192,"specu'
    'lative":false,"is_processing":false},{"id":3,"n_ctx":8192,"speculative":false,"i'
    's_processing":false}]'
)
