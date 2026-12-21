--
-- PostgreSQL database dump
--


-- Dumped from database version 18.7
-- Dumped by pg_dump version 18.7

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: client_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.client_sessions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    token_hash character varying(64) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_active_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    CONSTRAINT chk_client_sessions_expires_at CHECK ((expires_at > created_at)),
    CONSTRAINT chk_client_sessions_last_active_at CHECK ((last_active_at >= created_at)),
    CONSTRAINT chk_client_sessions_revoked_at CHECK ((revoked_at >= created_at))
);


--
-- Name: conversations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    client_session_id uuid NOT NULL,
    title character varying(255),
    channel character varying(20) DEFAULT 'TEXT'::character varying NOT NULL,
    status character varying(20) DEFAULT 'ACTIVE'::character varying NOT NULL,
    summary text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    ended_at timestamp with time zone,
    deleted_at timestamp with time zone,
    CONSTRAINT chk_conversations_channel CHECK (((channel)::text = ANY ((ARRAY['TEXT'::character varying, 'VOICE'::character varying, 'PHONE'::character varying])::text[]))),
    CONSTRAINT chk_conversations_deleted_at CHECK ((deleted_at >= created_at)),
    CONSTRAINT chk_conversations_ended_at CHECK ((ended_at >= created_at)),
    CONSTRAINT chk_conversations_status CHECK (((status)::text = ANY ((ARRAY['ACTIVE'::character varying, 'WAITING'::character varying, 'TRANSFERRED'::character varying, 'COMPLETED'::character varying, 'ABANDONED'::character varying, 'FAILED'::character varying])::text[])))
);


--
-- Name: messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.messages (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    conversation_id uuid NOT NULL,
    parent_message_id uuid,
    role character varying(20) NOT NULL,
    modality character varying(20) DEFAULT 'TEXT'::character varying NOT NULL,
    sequence_no bigint NOT NULL,
    status character varying(20) DEFAULT 'PENDING'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT chk_messages_deleted_at CHECK ((deleted_at >= created_at)),
    CONSTRAINT chk_messages_modality CHECK (((modality)::text = ANY ((ARRAY['TEXT'::character varying, 'VOICE'::character varying, 'MULTIMODAL'::character varying])::text[]))),
    CONSTRAINT chk_messages_parent CHECK ((parent_message_id <> id)),
    CONSTRAINT chk_messages_role CHECK (((role)::text = ANY ((ARRAY['USER'::character varying, 'ASSISTANT'::character varying, 'SYSTEM'::character varying, 'TOOL'::character varying, 'AGENT'::character varying])::text[]))),
    CONSTRAINT chk_messages_sequence_no CHECK ((sequence_no >= 0)),
    CONSTRAINT chk_messages_status CHECK (((status)::text = ANY ((ARRAY['PENDING'::character varying, 'PROCESSING'::character varying, 'COMPLETED'::character varying, 'FAILED'::character varying, 'CANCELLED'::character varying])::text[])))
);


--
-- Name: client_sessions client_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.client_sessions
    ADD CONSTRAINT client_sessions_pkey PRIMARY KEY (id);


--
-- Name: client_sessions client_sessions_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.client_sessions
    ADD CONSTRAINT client_sessions_token_hash_key UNIQUE (token_hash);


--
-- Name: conversations conversations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_pkey PRIMARY KEY (id);


--
-- Name: messages messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_pkey PRIMARY KEY (id);


--
-- Name: messages uq_messages_conversation_sequence; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT uq_messages_conversation_sequence UNIQUE (conversation_id, sequence_no);


--
-- Name: idx_client_sessions_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_client_sessions_expires_at ON public.client_sessions USING btree (expires_at);


--
-- Name: idx_conversations_client_session; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_conversations_client_session ON public.conversations USING btree (client_session_id, created_at DESC);


--
-- Name: idx_messages_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_messages_parent ON public.messages USING btree (parent_message_id);


--
-- Name: conversations conversations_client_session_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_client_session_id_fkey FOREIGN KEY (client_session_id) REFERENCES public.client_sessions(id) ON DELETE RESTRICT;


--
-- Name: messages messages_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;


--
-- Name: messages messages_parent_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_parent_message_id_fkey FOREIGN KEY (parent_message_id) REFERENCES public.messages(id) ON DELETE SET NULL;


--
-- PostgreSQL database dump complete
--


